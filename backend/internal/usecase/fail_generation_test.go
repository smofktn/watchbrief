package usecase

import (
	"context"
	"errors"
	"github.com/smofktn/watchbrief/backend/internal/domain"
	"testing"
	"time"
)

type failureStoreFunc func(context.Context, string, string, string, time.Time) error

func (f failureStoreFunc) FailGeneration(c context.Context, j, a, k string, at time.Time) error {
	return f(c, j, a, k, at)
}
func TestFailGenerationValidationAndNormalization(t *testing.T) {
	const id = "00000000000000000000000123"
	at := time.Date(2026, 12, 10, 10, 0, 0, 123456789, time.FixedZone("JST", 9*3600))
	calls := 0
	store := failureStoreFunc(func(_ context.Context, j, a, k string, got time.Time) error {
		calls++
		if j != id || a != id || !domain.ValidWorkerFailure(k) || got.Location() != time.UTC || !got.Equal(at.Truncate(time.Microsecond)) {
			t.Fatal("invalid normalized request")
		}
		return errors.New("private database failure")
	})
	for _, kind := range []string{"ai_error", "invalid_output", "unexpected_error"} {
		uc := FailGeneration{Store: store, Clock: func() time.Time { return at }}
		if uc.Execute(context.Background(), id, id, kind) != domain.ErrGenerationFailure {
			t.Fatal("private error escaped")
		}
	}
	if calls != 3 {
		t.Fatal("valid requests not forwarded")
	}
	for _, kind := range []string{"", "timeout", "worker_interrupted", "persistence_error", "private reason"} {
		if (FailGeneration{Store: store}).Execute(context.Background(), id, id, kind) != domain.ErrGenerationFailure {
			t.Fatal("unsupported failure accepted")
		}
	}
	for _, when := range []time.Time{{}, time.Date(10000, 1, 1, 0, 0, 0, 0, time.UTC)} {
		if (FailGeneration{Store: store, Clock: func() time.Time { return when }}).Execute(context.Background(), id, id, "ai_error") != domain.ErrGenerationFailure {
			t.Fatal("invalid time accepted")
		}
	}
	for _, ids := range [][2]string{{"bad", id}, {id, "bad"}} {
		if (FailGeneration{Store: store}).Execute(context.Background(), ids[0], ids[1], "ai_error") != domain.ErrGenerationFailure {
			t.Fatal("invalid ID accepted")
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if (FailGeneration{Store: store}).Execute(ctx, id, id, "ai_error") != domain.ErrGenerationFailure {
		t.Fatal("canceled context accepted")
	}
	if (FailGeneration{}).Execute(context.Background(), id, id, "ai_error") != domain.ErrGenerationFailure {
		t.Fatal("missing store accepted")
	}
	if calls != 3 {
		t.Fatal("invalid requests reached store")
	}
	if (FailGeneration{Store: failureStoreFunc(func(context.Context, string, string, string, time.Time) error { return nil }), Clock: func() time.Time { return at }}).Execute(context.Background(), id, id, "ai_error") != nil {
		t.Fatal("valid request failed")
	}
}
