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

type CollectionDeleter interface {
	Delete(context.Context, [32]byte, string, string, domain.CollectionDeletion) error
}

func readCollectionDeletion(body []byte) (domain.CollectionDeletion, error) {
	var input domain.CollectionDeletion
	invalid := errors.New("invalid collection deletion JSON")
	if !utf8.Valid(body) || !validJSONUnicode(body) {
		return input, invalid
	}
	d := json.NewDecoder(bytes.NewReader(body))
	token, err := d.Token()
	if err != nil || token != json.Delim('{') {
		return input, invalid
	}
	token, err = d.Token()
	if err != nil || token != "version" || d.Decode(&input.Version) != nil || !domain.ValidCollectionVersion(input.Version) {
		return input, invalid
	}
	token, err = d.Token()
	if err != nil || token != json.Delim('}') || d.Decode(new(any)) != io.EOF {
		return input, invalid
	}
	return input, nil
}
func collectionDeleteHandler(service CollectionDeleter, logger *slog.Logger) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_, digest, ok := sessionToken(r)
		if !ok {
			writeError(w, 401, "unauthenticated", "ログインしてください。")
			return
		}
		media, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
		if err != nil || media != "application/json" || len(r.Header.Values("Idempotency-Key")) != 1 || !domain.ValidCreationKey(r.Header.Get("Idempotency-Key")) {
			writeError(w, 400, "invalid_request", "削除要求を確認してください。")
			return
		}
		r.Body = http.MaxBytesReader(w, r.Body, 1048576)
		defer r.Body.Close()
		body, err := io.ReadAll(r.Body)
		if err != nil {
			writeError(w, 400, "invalid_request", "削除要求を確認してください。")
			return
		}
		input, err := readCollectionDeletion(body)
		if err != nil {
			writeError(w, 400, "invalid_request", "削除要求を確認してください。")
			return
		}
		ctx, cancel := context.WithTimeout(r.Context(), 10*time.Second)
		defer cancel()
		if err := service.Delete(ctx, digest, r.PathValue("id"), r.Header.Get("Idempotency-Key"), input); err != nil {
			switch {
			case errors.Is(err, domain.ErrUnauthenticated):
				writeError(w, 401, "unauthenticated", "ログインしてください。")
			case errors.Is(err, domain.ErrInvalidIdentifier):
				writeError(w, 400, "invalid_request", "削除要求を確認してください。")
			case errors.Is(err, domain.ErrResourceNotFound):
				writeError(w, 404, "not_found", "見つかりません。")
			case errors.Is(err, domain.ErrCollectionDeleteConflict):
				writeError(w, 409, "delete_conflict", "別の更新が保存されています。最新値を確認して削除をやり直してください。")
			case errors.Is(err, domain.ErrCollectionDeleteRequestConflict):
				writeError(w, 409, "delete_request_conflict", "同じ削除要求の内容が一致しません。最新の設定を確認してください。")
			case errors.Is(err, domain.ErrCollectionHasActiveJobs):
				writeError(w, 409, "collection_has_active_jobs", "生成完了後に再度削除してください。")
			default:
				logger.Error("collection_delete_failed", "operation", "collection_delete", "stage", "authenticate_or_delete", "result", "failed", "version", "issue-118")
				writeError(w, 500, "internal_error", "削除結果を確認できません。同じ要求で再試行してください。")
			}
			return
		}
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(204)
	})
}
