package httpapi

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"log/slog"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type deletionResult struct {
	*collectionResult
	calls int
	err   error
}

func (s *deletionResult) Delete(_ context.Context, _ [32]byte, id, key string, input domain.CollectionDeletion) error {
	s.calls++
	if id != "01ARZ3NDEKTSV4RRFFQ69G5FAV" || key != "00112233-4455-4677-8899-aabbccddeeff" || input.Version != "1" {
		return errors.New("unexpected input")
	}
	return s.err
}
func TestCollectionDeletionHTTP(t *testing.T) {
	const origin = "http://127.0.0.1:5173"
	for _, tc := range []struct {
		name, body    string
		err           error
		status, calls int
		code          string
	}{
		{"deleted", `{"version":"1"}`, nil, 204, 1, ""},
		{"duplicate", `{"version":"1","version":"1"}`, nil, 400, 0, "invalid_request"},
		{"extra", `{"version":"1","enabled":false}`, nil, 400, 0, "invalid_request"},
		{"null", `{"version":null}`, nil, 400, 0, "invalid_request"},
		{"number", `{"version":1}`, nil, 400, 0, "invalid_request"},
		{"zero", `{"version":"0"}`, nil, 400, 0, "invalid_request"},
		{"trailing", `{"version":"1"}{}`, nil, 400, 0, "invalid_request"},
		{"conflict", `{"version":"1"}`, domain.ErrCollectionDeleteConflict, 409, 1, "delete_conflict"},
		{"active", `{"version":"1"}`, domain.ErrCollectionHasActiveJobs, 409, 1, "collection_has_active_jobs"},
		{"key collision", `{"version":"1"}`, domain.ErrCollectionDeleteRequestConflict, 409, 1, "delete_request_conflict"},
		{"missing", `{"version":"1"}`, domain.ErrResourceNotFound, 404, 1, "not_found"},
		{"expired", `{"version":"1"}`, domain.ErrUnauthenticated, 401, 1, "unauthenticated"},
		{"database", `{"version":"1"}`, errors.New("private database marker"), 500, 1, "internal_error"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			service := &deletionResult{collectionResult: &collectionResult{}, err: tc.err}
			var logs bytes.Buffer
			h, err := NewHandler(origin, &loginResult{}, &currentResult{}, &logoutResult{}, slog.New(slog.NewJSONHandler(&logs, nil)), service)
			if err != nil {
				t.Fatal(err)
			}
			r := httptest.NewRequest("DELETE", "/api/collections/01ARZ3NDEKTSV4RRFFQ69G5FAV", strings.NewReader(tc.body))
			r.Header.Set("Origin", origin)
			r.Header.Set("Content-Type", "application/json")
			r.Header.Set("Idempotency-Key", "00112233-4455-4677-8899-aabbccddeeff")
			r.Header.Set("Cookie", SessionCookieName+"="+base64.RawURLEncoding.EncodeToString(make([]byte, 32)))
			w := httptest.NewRecorder()
			h.ServeHTTP(w, r)
			if w.Code != tc.status || service.calls != tc.calls || w.Header().Get("Cache-Control") != "no-store" {
				t.Fatal("deletion boundary")
			}
			if tc.code != "" && !strings.Contains(w.Body.String(), tc.code) {
				t.Fatal("error classification")
			}
			if w.Code == 204 && w.Body.Len() != 0 {
				t.Fatal("204 body")
			}
			if strings.Contains(w.Body.String(), "private database") {
				t.Fatal("private error leaked")
			}
			if strings.Contains(logs.String(), "private database") || strings.Contains(logs.String(), "00112233-4455-4677-8899-aabbccddeeff") || strings.Contains(logs.String(), r.Header.Get("Cookie")) {
				t.Fatal("private deletion input logged")
			}
			if tc.status == 500 {
				var entry map[string]any
				if json.Unmarshal(logs.Bytes(), &entry) != nil {
					t.Fatal("invalid structured log")
				}
				for _, field := range []string{"time", "msg", "operation", "stage", "result", "version"} {
					if entry[field] == nil || entry[field] == "" {
						t.Fatal("missing safe log field")
					}
				}
			} else if logs.Len() != 0 {
				t.Fatal("unexpected deletion input log")
			}
		})
	}
}
