package httpapi

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"mime"
	"net/http"
	"time"
	"unicode/utf8"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type CollectionUpdater interface {
	Update(context.Context, [32]byte, string, string, domain.CollectionUpdate) (domain.CollectionUpdateResult, error)
}

func collectionUpdateHandler(service CollectionUpdater, logger *slog.Logger) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, digest, ok := sessionToken(r)
		if !ok {
			writeError(w, 401, "unauthenticated", "ログインしてください。")
			return
		}
		media, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
		if err != nil || media != "application/json" || len(r.Header.Values("Idempotency-Key")) != 1 || !domain.ValidCreationKey(r.Header.Get("Idempotency-Key")) {
			writeError(w, 400, "invalid_request", "入力内容と更新要求を確認してください。")
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 1048576)
		defer r.Body.Close()
		body, err := io.ReadAll(r.Body)
		if err != nil {
			writeError(w, 400, "invalid_request", "入力内容を確認してください。")
			return
		}
		input, err := readCollectionUpdate(body)
		if err != nil {
			writeError(w, 400, "invalid_request", "入力内容を確認してください。")
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
		defer cancel()
		result, err := service.Update(ctx, digest, r.PathValue("id"), r.Header.Get("Idempotency-Key"), input)
		if err != nil {
			var invalid *domain.CollectionInputError
			switch {
			case errors.Is(err, domain.ErrUnauthenticated):
				writeError(w, 401, "unauthenticated", "ログインしてください。")
			case errors.Is(err, domain.ErrResourceNotFound):
				writeError(w, 404, "not_found", "見つかりません。")
			case errors.As(err, &invalid), errors.Is(err, domain.ErrInvalidIdentifier):
				writeError(w, 400, "invalid_request", "入力内容と更新要求を確認してください。")
			case errors.Is(err, domain.ErrUpdateConflict):
				writeError(w, 409, "update_conflict", "別の更新が保存されています。最新値を確認してください。")
			case errors.Is(err, domain.ErrUpdateRequestConflict):
				writeError(w, 409, "update_request_conflict", "同じ更新要求の内容が一致しません。詳細で保存結果を確認してください。")
			case errors.Is(err, domain.ErrCollectionNotStopped):
				writeError(w, 409, "collection_not_stopped", "停止中のコレクションだけ編集できます。")
			case errors.Is(err, domain.ErrCollectionNotReady):
				writeError(w, 409, "collection_not_ready", "ONのウォッチ対象と生成スケジュールが必要です。")
			default:
				logger.Error("collection_update_failed", "operation", "collection_update", "stage", "authenticate_or_save", "result", "failed", "version", "issue-74")
				writeError(w, 500, "internal_error", "保存結果を確認できません。同じ内容で再試行してください。")
			}
			return
		}
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")
		_ = json.NewEncoder(w).Encode(result)
	})
}

func readCollectionUpdate(body []byte) (domain.CollectionUpdate, error) {
	var input domain.CollectionUpdate
	invalid := errors.New("invalid collection update JSON")
	if !utf8.Valid(body) || !validJSONUnicode(body) {
		return input, invalid
	}
	d := json.NewDecoder(bytes.NewReader(body))
	t, err := d.Token()
	if err != nil || t != json.Delim('{') {
		return input, invalid
	}
	fields := map[string]json.RawMessage{}
	for d.More() {
		token, err := d.Token()
		name, ok := token.(string)
		if _, duplicate := fields[name]; err != nil || !ok || duplicate {
			return input, invalid
		}
		var raw json.RawMessage
		if d.Decode(&raw) != nil {
			return input, invalid
		}
		fields[name] = raw
	}
	if t, err = d.Token(); err != nil || t != json.Delim('}') || d.Decode(new(any)) != io.EOF || (len(fields) != 2 && len(fields) < 5) || len(fields) > 13 {
		return input, invalid
	}
	if json.Unmarshal(fields["version"], &input.Version) != nil || !domain.ValidCollectionVersion(input.Version) {
		return input, invalid
	}
	delete(fields, "version")
	if raw, exists := fields["enabled"]; exists {
		var enabled bool
		if bytes.Equal(bytes.TrimSpace(raw), []byte("null")) || json.Unmarshal(raw, &enabled) != nil {
			return input, invalid
		}
		input.Enabled = &enabled
		delete(fields, "enabled")
		if len(fields) == 0 {
			input.StateOnly = true
			return input, nil
		}
	}
	if rawTargets, exists := fields["targets"]; exists {
		if bytes.Equal(bytes.TrimSpace(rawTargets), []byte("null")) {
			return input, invalid
		}
		var rows []json.RawMessage
		if json.Unmarshal(rawTargets, &rows) != nil || len(rows) > 20 {
			return input, invalid
		}
		for _, row := range rows {
			target, err := readTargetChange(row)
			if err != nil {
				return input, invalid
			}
			input.Targets = append(input.Targets, target)
		}
		delete(fields, "targets")
	}

	if rawSources, exists := fields["sources"]; exists {
		if bytes.Equal(bytes.TrimSpace(rawSources), []byte("null")) {
			return input, invalid
		}
		var rows []json.RawMessage
		if json.Unmarshal(rawSources, &rows) != nil || len(rows) > 20 {
			return input, invalid
		}
		for _, row := range rows {
			source, err := readSourceChange(row)
			if err != nil {
				return input, invalid
			}
			input.Sources = append(input.Sources, source)
		}
		delete(fields, "sources")
	}
	if raw, exists := fields["schedule"]; exists {
		change, err := readScheduleChange(raw)
		if err != nil {
			return input, invalid
		}
		input.Schedule = &change
		delete(fields, "schedule")
	}
	if raw, exists := fields["target_order"]; exists {
		if bytes.Equal(bytes.TrimSpace(raw), []byte("null")) {
			return input, invalid
		}
		var rows []json.RawMessage
		if json.Unmarshal(raw, &rows) != nil {
			return input, invalid
		}
		order := make([]domain.TargetOrderEntry, 0, len(rows))
		for _, row := range rows {
			entry, err := readTargetOrderEntry(row)
			if err != nil {
				return input, invalid
			}
			order = append(order, entry)
		}
		input.TargetOrder = &order
		delete(fields, "target_order")
	}
	if raw, exists := fields["delete_source_ids"]; exists {
		if bytes.Equal(bytes.TrimSpace(raw), []byte("null")) {
			return input, invalid
		}
		var ids []string
		if json.Unmarshal(raw, &ids) != nil || len(ids) > 20 {
			return input, invalid
		}
		input.DeleteSourceIDs = ids
		delete(fields, "delete_source_ids")
	}
	if raw, exists := fields["delete_schedule_id"]; exists {
		var id string
		if json.Unmarshal(raw, &id) != nil || !domain.ValidIdentifier(id) {
			return input, invalid
		}
		input.DeleteScheduleID = &id
		delete(fields, "delete_schedule_id")
	}
	if raw, exists := fields["delete_target_ids"]; exists {
		if bytes.Equal(bytes.TrimSpace(raw), []byte("null")) || json.Unmarshal(raw, &input.DeleteTargetIDs) != nil || len(input.DeleteTargetIDs) > 20 {
			return input, invalid
		}
		delete(fields, "delete_target_ids")
	}
	raw, err := json.Marshal(fields)
	if err != nil {
		return input, invalid
	}
	input.NewCollection, err = readNewCollection(raw)
	return input, err
}

func readTargetChange(body []byte) (domain.TargetChange, error) {
	var target domain.TargetChange
	invalid := errors.New("invalid target change JSON")
	d := json.NewDecoder(bytes.NewReader(body))
	token, err := d.Token()
	if err != nil || token != json.Delim('{') {
		return target, invalid
	}
	fields := map[string]json.RawMessage{}
	for d.More() {
		token, err := d.Token()
		name, ok := token.(string)
		if _, duplicate := fields[name]; err != nil || !ok || duplicate {
			return target, invalid
		}
		var raw json.RawMessage
		if d.Decode(&raw) != nil {
			return target, invalid
		}
		fields[name] = raw
	}
	if token, err = d.Token(); err != nil || token != json.Delim('}') || d.Decode(new(any)) != io.EOF || (len(fields) < 3 || len(fields) > 5) {
		return target, invalid
	}
	for name := range fields {
		if name != "id" && name != "name" && name != "instruction" && name != "client_key" && name != "enabled" {
			return target, invalid
		}
	}
	id, exists := fields["id"]
	if !exists || json.Unmarshal(id, &target.ID) != nil {
		return target, invalid
	}
	var name, instruction *string
	if json.Unmarshal(fields["name"], &name) != nil || name == nil || json.Unmarshal(fields["instruction"], &instruction) != nil || instruction == nil {
		return target, invalid
	}
	target.Name, target.Instruction = *name, *instruction
	if raw, exists := fields["client_key"]; exists {
		var clientKey *string
		if json.Unmarshal(raw, &clientKey) != nil || clientKey == nil {
			return target, invalid
		}
		target.ClientKey = clientKey
	}
	if raw, exists := fields["enabled"]; exists {
		value := bytes.TrimSpace(raw)
		if !bytes.Equal(value, []byte("true")) && !bytes.Equal(value, []byte("false")) {
			return target, invalid
		}
		enabled := bytes.Equal(value, []byte("true"))
		target.Enabled = &enabled
	}
	return target, nil
}

func readTargetOrderEntry(body []byte) (domain.TargetOrderEntry, error) {
	var entry domain.TargetOrderEntry
	invalid := errors.New("invalid target order entry JSON")
	d := json.NewDecoder(bytes.NewReader(body))
	token, err := d.Token()
	if err != nil || token != json.Delim('{') {
		return entry, invalid
	}
	fields := map[string]json.RawMessage{}
	for d.More() {
		token, err := d.Token()
		name, ok := token.(string)
		if _, duplicate := fields[name]; err != nil || !ok || duplicate {
			return entry, invalid
		}
		var raw json.RawMessage
		if d.Decode(&raw) != nil {
			return entry, invalid
		}
		fields[name] = raw
	}
	if token, err = d.Token(); err != nil || token != json.Delim('}') || d.Decode(new(any)) != io.EOF || len(fields) != 1 {
		return entry, invalid
	}
	if raw, exists := fields["id"]; exists {
		if json.Unmarshal(raw, &entry.ID) != nil || entry.ID == nil {
			return entry, invalid
		}
		return entry, nil
	}
	if raw, exists := fields["client_key"]; exists {
		if json.Unmarshal(raw, &entry.ClientKey) != nil || entry.ClientKey == nil {
			return entry, invalid
		}
		return entry, nil
	}
	return entry, invalid
}

func readSourceChange(body []byte) (domain.SourceChange, error) {
	var source domain.SourceChange
	invalid := errors.New("invalid source change JSON")
	d := json.NewDecoder(bytes.NewReader(body))
	t, err := d.Token()
	if err != nil || t != json.Delim('{') {
		return source, invalid
	}
	fields := map[string]json.RawMessage{}
	for d.More() {
		t, err := d.Token()
		name, ok := t.(string)
		if _, duplicate := fields[name]; err != nil || !ok || duplicate {
			return source, invalid
		}
		var raw json.RawMessage
		if d.Decode(&raw) != nil {
			return source, invalid
		}
		fields[name] = raw
	}
	if t, err = d.Token(); err != nil || t != json.Delim('}') || d.Decode(new(any)) != io.EOF || len(fields) != 5 {
		return source, invalid
	}
	id, exists := fields["id"]
	if !exists || json.Unmarshal(id, &source.ID) != nil {
		return source, invalid
	}
	for name, dest := range map[string]*string{"watch_target_id": &source.WatchTargetID, "name": &source.Name, "url": &source.URL, "instruction": &source.Instruction} {
		var value *string
		if json.Unmarshal(fields[name], &value) != nil || value == nil {
			return source, invalid
		}
		*dest = *value
	}
	return source, nil
}

func readScheduleChange(body []byte) (domain.ScheduleChange, error) {
	var schedule domain.ScheduleChange
	invalid := errors.New("invalid schedule change JSON")
	d := json.NewDecoder(bytes.NewReader(body))
	token, err := d.Token()
	if err != nil || token != json.Delim('{') {
		return schedule, invalid
	}
	fields := map[string]json.RawMessage{}
	for d.More() {
		token, err := d.Token()
		name, ok := token.(string)
		if _, duplicate := fields[name]; err != nil || !ok || duplicate {
			return schedule, invalid
		}
		var raw json.RawMessage
		if d.Decode(&raw) != nil {
			return schedule, invalid
		}
		fields[name] = raw
	}
	if token, err = d.Token(); err != nil || token != json.Delim('}') || d.Decode(new(any)) != io.EOF || len(fields) != 2 {
		return schedule, invalid
	}
	id, exists := fields["id"]
	if !exists || json.Unmarshal(id, &schedule.ID) != nil {
		return schedule, invalid
	}
	var expression *string
	if json.Unmarshal(fields["cron_expression"], &expression) != nil || expression == nil {
		return schedule, invalid
	}
	schedule.CronExpression = *expression
	return schedule, nil
}
