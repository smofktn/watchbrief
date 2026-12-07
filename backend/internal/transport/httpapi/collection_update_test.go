package httpapi

import (
	"bytes"
	"context"
	"encoding/base64"
	"errors"
	"log/slog"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/smofktn/watchbrief/backend/internal/domain"
	"github.com/smofktn/watchbrief/backend/internal/usecase"
)

type updateResult struct {
	collectionResult
	calls   int
	err     error
	input   domain.CollectionUpdate
	id, key string
}

func (s *updateResult) Update(_ context.Context, _ [32]byte, id, key string, input domain.CollectionUpdate) (domain.CollectionUpdateResult, error) {
	s.calls++
	s.input = input
	s.id = id
	s.key = key
	return domain.CollectionUpdateResult{ID: id, Version: "2"}, s.err
}

type enabledBoundaryStore struct {
	calls int
	input domain.CollectionUpdate
}

func (s *enabledBoundaryStore) UserIDBySessionHash(context.Context, [32]byte) (string, error) {
	return "fictional-owner", nil
}
func (s *enabledBoundaryStore) UpdateOwnedCollection(_ context.Context, _, id, _ string, _ [32]byte, input domain.CollectionUpdate) (domain.CollectionUpdateResult, error) {
	s.calls++
	s.input = input
	return domain.CollectionUpdateResult{ID: id, Version: "2"}, nil
}

type enabledBoundaryService struct {
	collectionResult
	update usecase.UpdateCollection
}

func (s *enabledBoundaryService) Update(ctx context.Context, digest [32]byte, id, key string, input domain.CollectionUpdate) (domain.CollectionUpdateResult, error) {
	return s.update.Update(ctx, digest, id, key, input)
}
func TestCollectionUpdateBoundary(t *testing.T) {
	const body = `{"name":"架空","research_instruction":"","initial_lookback_mode":"ai","initial_lookback_days":null,"version":"1"}`
	const key = "00112233-4455-4677-8899-aabbccddeeff"
	const id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
	const origin = "http://127.0.0.1:5173"
	cookie := SessionCookieName + "=" + base64.RawURLEncoding.EncodeToString(make([]byte, 32))
	for _, tc := range []struct {
		name, body, key, origin, cookie string
		err                             error
		status, calls                   int
	}{
		{"save", body, key, origin, cookie, nil, 200, 1},
		{"no origin", body, key, "", cookie, nil, 403, 0},
		{"foreign origin", body, key, "https://example.invalid", cookie, nil, 403, 0},
		{"no cookie", body, key, origin, "", nil, 401, 0},
		{"duplicate cookie", body, key, origin, cookie + "; " + cookie, nil, 401, 0},
		{"no key", body, "", origin, cookie, nil, 400, 0},
		{"null", "null", key, origin, cookie, nil, 400, 0},
		{"duplicate", strings.TrimSuffix(body, "}") + `,"version":"2"}`, key, origin, cookie, nil, 400, 0},
		{"unknown", strings.TrimSuffix(body, "}") + `,"owner":true}`, key, origin, cookie, nil, 400, 0},
		{"numeric version", strings.Replace(body, `"version":"1"`, `"version":1`, 1), key, origin, cookie, nil, 400, 0},
		{"missing", strings.Replace(body, `,"version":"1"`, "", 1), key, origin, cookie, nil, 400, 0},
		{"null version", strings.Replace(body, `"version":"1"`, `"version":null`, 1), key, origin, cookie, nil, 400, 0},
		{"unpaired", strings.Replace(body, "架空", `\ud800`, 1), key, origin, cookie, nil, 400, 0},
		{"extra", body + "{}", key, origin, cookie, nil, 400, 0},
		{"too big", strings.Repeat(" ", 1048577), key, origin, cookie, nil, 400, 0},
		{"invalid utf8", string([]byte{0xff}), key, origin, cookie, nil, 400, 0},
		{"expired", body, key, origin, cookie, domain.ErrUnauthenticated, 401, 1},
		{"hidden", body, key, origin, cookie, domain.ErrResourceNotFound, 404, 1},
		{"invalid ID", body, key, origin, cookie, domain.ErrInvalidIdentifier, 400, 1},
		{"invalid fields", body, key, origin, cookie, &domain.CollectionInputError{}, 400, 1},
		{"version conflict", body, key, origin, cookie, domain.ErrUpdateConflict, 409, 1},
		{"key conflict", body, key, origin, cookie, domain.ErrUpdateRequestConflict, 409, 1},
		{"enabled", body, key, origin, cookie, domain.ErrCollectionNotStopped, 409, 1},
		{"not ready", body, key, origin, cookie, domain.ErrCollectionNotReady, 409, 1},
		{"failure", body, key, origin, cookie, errors.New("private database detail"), 500, 1},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := &updateResult{err: tc.err}
			var logs bytes.Buffer
			h, err := NewHandler(origin, &loginResult{}, &currentResult{}, &logoutResult{}, slog.New(slog.NewJSONHandler(&logs, nil)), s)
			if err != nil {
				t.Fatal(err)
			}
			r := httptest.NewRequest("PATCH", "/api/collections/"+id, strings.NewReader(tc.body))
			r.Header.Set("Content-Type", "application/json")
			r.Header.Set("Origin", tc.origin)
			r.Header.Set("Cookie", tc.cookie)
			r.Header.Set("Idempotency-Key", tc.key)
			w := httptest.NewRecorder()
			h.ServeHTTP(w, r)
			if w.Code != tc.status || s.calls != tc.calls || w.Header().Get("Cache-Control") != "no-store" || w.Header().Get("Set-Cookie") != "" {
				t.Fatal("wrong boundary or side effect")
			}
			if strings.Contains(w.Body.String()+logs.String(), "private database") || strings.Contains(logs.String(), "架空") || strings.Contains(logs.String(), key) || strings.Contains(logs.String(), cookie) {
				t.Fatal("private data exposed")
			}
			if tc.status == 200 && (s.id != id || s.key != key || s.input.Version != "1" || s.input.Name != "架空") {
				t.Fatal("update contract changed")
			}
		})
	}
}

func TestTargetChangeStrictJSON(t *testing.T) {
	base := `{"name":"架空","research_instruction":"","initial_lookback_mode":"ai","initial_lookback_days":null,"version":"1"`
	for _, value := range []string{`null`, `{}`, `[null]`, `[{"id":null,"name":"x"}]`, `[{"id":null,"name":"x","instruction":null}]`, `[{"id":null,"name":"x","name":"y","instruction":""}]`, `[{"name":"x","instruction":"","extra":null}]`, `[{"id":1,"name":"x","instruction":""}]`, `[{"id":null,"name":"\ud800","instruction":""}]`} {
		if _, err := readCollectionUpdate([]byte(base + `,"targets":` + value + `}`)); err == nil {
			t.Fatal("accepted invalid target shape")
		}
	}
	good := `[{"id":null,"name":"架空対象","instruction":""}]`
	input, err := readCollectionUpdate([]byte(base + `,"targets":` + good + `}`))
	if err != nil || len(input.Targets) != 1 || input.Targets[0].ID != nil || input.Targets[0].Name != "架空対象" {
		t.Fatal("valid target not preserved")
	}
	large := strings.Repeat(" ", 70000) + base + `,"targets":` + good + `}`
	if _, err := readCollectionUpdate([]byte(large)); err != nil {
		t.Fatal("valid JSON above old limit rejected by parser")
	}
}

func TestWatchTargetEnabledJSONBoundary(t *testing.T) {
	const id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
	const key = "00112233-4455-4677-8899-aabbccddeeff"
	const origin = "http://127.0.0.1:5173"
	const base = `{"name":"架空","research_instruction":"","initial_lookback_mode":"ai","initial_lookback_days":null,"version":"1","targets":[`
	const suffix = `]}`
	cookie := SessionCookieName + "=" + base64.RawURLEncoding.EncodeToString(make([]byte, 32))
	for _, tc := range []struct {
		name, row     string
		status, calls int
		wantEnabled   *bool
	}{
		{name: "existing false", row: `{"id":"` + id + `","name":"対象","instruction":"","enabled":false}`, status: 200, calls: 1, wantEnabled: boolPointer(false)},
		{name: "existing true", row: `{"id":"` + id + `","name":"対象","instruction":"","enabled":true}`, status: 200, calls: 1, wantEnabled: boolPointer(true)},
		{name: "new false", row: `{"id":null,"name":"対象","instruction":"","enabled":false}`, status: 400},
		{name: "new true", row: `{"id":null,"name":"対象","instruction":"","enabled":true}`, status: 400},
		{name: "null", row: `{"id":"` + id + `","name":"対象","instruction":"","enabled":null}`, status: 400},
		{name: "string", row: `{"id":"` + id + `","name":"対象","instruction":"","enabled":"false"}`, status: 400},
		{name: "number", row: `{"id":"` + id + `","name":"対象","instruction":"","enabled":0}`, status: 400},
		{name: "duplicate", row: `{"id":"` + id + `","name":"対象","instruction":"","enabled":false,"enabled":true}`, status: 400},
	} {
		t.Run(tc.name, func(t *testing.T) {
			input := base + tc.row + suffix
			store := &enabledBoundaryStore{}
			service := &enabledBoundaryService{update: usecase.UpdateCollection{Store: store}}
			h, err := NewHandler(origin, &loginResult{}, &currentResult{}, &logoutResult{}, slog.New(slog.NewJSONHandler(&bytes.Buffer{}, nil)), service)
			if err != nil {
				t.Fatal(err)
			}
			r := httptest.NewRequest("PATCH", "/api/collections/"+id, strings.NewReader(input))
			r.Header.Set("Content-Type", "application/json")
			r.Header.Set("Origin", origin)
			r.Header.Set("Cookie", cookie)
			r.Header.Set("Idempotency-Key", key)
			w := httptest.NewRecorder()
			h.ServeHTTP(w, r)
			if w.Code != tc.status || store.calls != tc.calls {
				t.Fatalf("status/calls = %d/%d", w.Code, store.calls)
			}
			if tc.wantEnabled != nil && (store.input.Targets[0].Enabled == nil || *store.input.Targets[0].Enabled != *tc.wantEnabled) {
				t.Fatal("explicit enabled value was not preserved")
			}
		})
	}
}

func boolPointer(value bool) *bool { return &value }

func TestTargetOrderStrictJSON(t *testing.T) {
	const existing = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
	const clientKey = "00112233-4455-4677-8899-aabbccddeeff"
	base := `{"name":"架空","research_instruction":"","initial_lookback_mode":"ai","initial_lookback_days":null,"version":"1"`
	body := base + `,"targets":[{"id":null,"name":"新規","instruction":"","client_key":"` + clientKey + `"}],"target_order":[{"id":"` + existing + `"},{"client_key":"` + clientKey + `"}]}`
	input, err := readCollectionUpdate([]byte(body))
	if err != nil || input.TargetOrder == nil || len(*input.TargetOrder) != 2 || input.Targets[0].ClientKey == nil || *input.Targets[0].ClientKey != clientKey {
		t.Fatal("valid target order not preserved")
	}
	if err := input.Validate(); err != nil {
		t.Fatal("valid complete order rejected", err)
	}
	for _, value := range []string{
		`null`, `{}`, `[null]`, `[{"id":null}]`, `[{"id":"` + existing + `","client_key":"` + clientKey + `"}]`,
		`[{"id":"` + existing + `","extra":1}]`, `[{"id":"` + existing + `","id":"` + existing + `"}]`,
		`[{"client_key":null}]`,
	} {
		if _, err := readCollectionUpdate([]byte(base + `,"target_order":` + value + `}`)); err == nil {
			t.Fatal("accepted invalid target-order JSON", value)
		}
	}
	parsedBadKey, err := readCollectionUpdate([]byte(base + `,"target_order":[{"client_key":"bad"}]}`))
	if err != nil || parsedBadKey.Validate() == nil {
		t.Fatal("invalid client key was accepted")
	}
	for _, candidate := range []string{
		strings.Replace(body, `,"client_key":"`+clientKey+`"`, `,"extra":true,"client_key":"`+clientKey+`"`, 1),
		strings.Replace(body, `{"client_key":"`+clientKey+`"}`, `{"client_key":"`+clientKey+`"},{"client_key":"`+clientKey+`"}`, 1),
		strings.Replace(body, `{"client_key":"`+clientKey+`"}`, `{"client_key":"`+clientKey+`"},{"id":"`+existing+`"}`, 1),
	} {
		parsed, err := readCollectionUpdate([]byte(candidate))
		if err != nil {
			continue
		}
		if parsed.Validate() == nil {
			t.Fatal("accepted duplicate or malformed complete order")
		}
	}
}

func TestSourceChangeStrictJSON(t *testing.T) {
	valid := `{"id":null,"watch_target_id":"01ARZ3NDEKTSV4RRFFQ69G5FAV","name":"架空","url":"https://example.com","instruction":""}`
	if _, err := readSourceChange([]byte(valid)); err != nil {
		t.Fatal(err)
	}
	for _, body := range []string{`null`, `[]`, `{}`, `{"id":null,"watch_target_id":"x","name":"x","url":"x","instruction":"","extra":1}`, `{"id":null,"id":null,"watch_target_id":"x","name":"x","url":"x","instruction":""}`, `{"id":null,"watch_target_id":null,"name":"x","url":"x","instruction":""}`, `{"id":null,"watch_target_id":"x","name":"x","url":null,"instruction":""}`, valid + `{}`} {
		if _, err := readSourceChange([]byte(body)); err == nil {
			t.Fatal("invalid source JSON accepted")
		}
	}
}

func TestScheduleChangeStrictJSON(t *testing.T) {
	base := `{"name":"架空","research_instruction":"","initial_lookback_mode":"ai","initial_lookback_days":null,"version":"1"`
	for _, value := range []string{`null`, `[]`, `{}`, `{"id":null}`, `{"cron_expression":"0 7 * * *"}`, `{"id":null,"cron_expression":null}`, `{"id":null,"cron_expression":7}`, `{"id":1,"cron_expression":"0 7 * * *"}`, `{"id":null,"id":null,"cron_expression":"0 7 * * *"}`, `{"id":null,"cron_expression":"0 7 * * *","extra":1}`, `{"id":null,"cron_expression":"\ud800"}`} {
		if _, err := readCollectionUpdate([]byte(base + `,"schedule":` + value + `}`)); err == nil {
			t.Fatal("accepted invalid schedule shape")
		}
	}
	input, err := readCollectionUpdate([]byte(base + `,"schedule":{"id":null,"cron_expression":" 0 7 * * * "},"targets":[],"sources":[]}`))
	if err != nil || input.Schedule == nil || input.Schedule.ID != nil || input.Schedule.CronExpression != " 0 7 * * * " {
		t.Fatal("schedule not preserved")
	}
}

func TestDeleteSourceIDsStrictJSON(t *testing.T) {
	base := `{"name":"架空","research_instruction":"","initial_lookback_mode":"ai","initial_lookback_days":null,"version":"1"`
	for _, value := range []string{`null`, `"id"`, `[1]`, `[null]`, `["bad"]`, `["01ARZ3NDEKTSV4RRFFQ69G5FAV","01ARZ3NDEKTSV4RRFFQ69G5FAV"]`} {
		input, err := readCollectionUpdate([]byte(base + `,"delete_source_ids":` + value + `}`))
		if err != nil {
			continue
		}
		if input.Validate() == nil {
			t.Fatalf("accepted malformed delete_source_ids %s", value)
		}
	}
	input, err := readCollectionUpdate([]byte(base + `,"delete_source_ids":["01ARZ3NDEKTSV4RRFFQ69G5FAV"]}`))
	if err != nil || len(input.DeleteSourceIDs) != 1 {
		t.Fatalf("valid delete_source_ids not parsed: %#v, %v", input.DeleteSourceIDs, err)
	}
	if _, err := readCollectionUpdate([]byte(base + `,"delete_source_ids":[],"delete_source_ids":[]}`)); err == nil {
		t.Fatal("duplicate root delete_source_ids accepted")
	}
}

func TestDeleteScheduleStrictJSON(t *testing.T) {
	base := `{"name":"架空","research_instruction":"","initial_lookback_mode":"ai","initial_lookback_days":null,"version":"1"`
	for _, value := range []string{`null`, `true`, `123`, `[]`, `""`, `"bad"`} {
		if _, err := readCollectionUpdate([]byte(base + `,"delete_schedule_id":` + value + `}`)); err == nil {
			t.Fatalf("accepted invalid schedule deletion %s", value)
		}
	}
	input, err := readCollectionUpdate([]byte(base + `,"delete_schedule_id":"01ARZ3NDEKTSV4RRFFQ69G5FAV"}`))
	if err != nil || input.Validate() != nil || input.DeleteScheduleID == nil {
		t.Fatal("valid deletion rejected", err)
	}
	input.Schedule = &domain.ScheduleChange{CronExpression: "0 7 * * *"}
	if input.Validate() == nil {
		t.Fatal("accepted schedule creation and deletion together")
	}
	id := "01ARZ3NDEKTSV4RRFFQ69G5FAW"
	input.Schedule.ID = &id
	if input.Validate() == nil {
		t.Fatal("accepted schedule edit and deletion together")
	}
	if _, err := readCollectionUpdate([]byte(base + `,"delete_schedule_id":"01ARZ3NDEKTSV4RRFFQ69G5FAV","delete_schedule_id":"01ARZ3NDEKTSV4RRFFQ69G5FAV"}`)); err == nil {
		t.Fatal("accepted duplicate root field")
	}
}

func TestDeleteTargetIDsStrictJSON(t *testing.T) {
	base := `{"name":"架空","research_instruction":"","initial_lookback_mode":"ai","initial_lookback_days":null,"version":"1"`
	for _, value := range []string{`null`, `true`, `123`, `"id"`, `[null]`, `[1]`, `["bad"]`, `["01ARZ3NDEKTSV4RRFFQ69G5FAV","01ARZ3NDEKTSV4RRFFQ69G5FAV"]`} {
		input, err := readCollectionUpdate([]byte(base + `,"delete_target_ids":` + value + `}`))
		if err == nil && input.Validate() == nil {
			t.Fatalf("accepted invalid deletion %s", value)
		}
	}
	for _, value := range []string{`[]`, `["01ARZ3NDEKTSV4RRFFQ69G5FAV"]`} {
		input, err := readCollectionUpdate([]byte(base + `,"delete_target_ids":` + value + `}`))
		if err != nil || input.Validate() != nil {
			t.Fatal("valid deletion rejected", err)
		}
	}
	if _, err := readCollectionUpdate([]byte(base + `,"delete_target_ids":[],"delete_target_ids":[]}`)); err == nil {
		t.Fatal("duplicate root field accepted")
	}
}

func TestCollectionStateRequestShapes(t *testing.T) {
	for _, enabled := range []string{"true", "false"} {
		minimal := `{"version":"1","enabled":` + enabled + `}`
		input, err := readCollectionUpdate([]byte(minimal))
		if err != nil || !input.StateOnly || input.Enabled == nil || input.Validate() != nil {
			t.Fatal("valid minimal state rejected", err)
		}
		full := `{"name":"架空","research_instruction":"","initial_lookback_mode":"ai","initial_lookback_days":null,"version":"1","enabled":` + enabled + `}`
		input, err = readCollectionUpdate([]byte(full))
		if err != nil || input.StateOnly || input.Enabled == nil || input.Validate() != nil {
			t.Fatal("valid full state rejected", err)
		}
	}
	for _, body := range []string{
		`{"version":"1","enabled":null}`, `{"version":"1","enabled":"false"}`, `{"version":"1","enabled":0}`,
		`{"version":1,"enabled":false}`, `{"version":"1","enabled":false,"name":"partial"}`,
		`{"version":"1","enabled":false,"state_only":true}`, `{"version":"1","enabled":false,"enabled":true}`,
	} {
		if _, err := readCollectionUpdate([]byte(body)); err == nil {
			t.Fatalf("invalid state shape accepted %s", body)
		}
	}
}
