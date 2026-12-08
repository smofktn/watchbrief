package usecase

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type heartbeatStoreFunc func(context.Context, string, time.Time) error

func (f heartbeatStoreFunc) UpdateGenerationHeartbeat(ctx context.Context, attemptID string, at time.Time) error {
	return f(ctx, attemptID, at)
}

func TestHeartbeatGenerationNormalizesInjectedTime(t *testing.T) {
	want := time.Date(2026, time.December, 9, 1, 2, 3, 123456000, time.UTC)
	input := want.In(time.FixedZone("test", 9*60*60)).Add(999 * time.Nanosecond)
	id := "00000000000000000000000123"
	called := false
	uc := HeartbeatGeneration{
		Store: heartbeatStoreFunc(func(_ context.Context, gotID string, at time.Time) error {
			called = true
			if gotID != id || !at.Equal(want) || at.Location() != time.UTC || at.Nanosecond()%1000 != 0 {
				t.Fatalf("unexpected heartbeat input: id=%s at=%s", gotID, at)
			}
			return nil
		}),
		Clock: func() time.Time { return input },
	}
	if err := uc.Execute(context.Background(), id); err != nil || !called {
		t.Fatalf("heartbeat failed or store was not called: %v", err)
	}
}

func TestHeartbeatGenerationRejectsInvalidRequestAndHidesStoreError(t *testing.T) {
	id := "00000000000000000000000123"
	storeCalls := 0
	store := heartbeatStoreFunc(func(context.Context, string, time.Time) error {
		storeCalls++
		return errors.New("private database details")
	})
	validTime := time.Date(2026, time.December, 9, 0, 0, 0, 0, time.UTC)
	cases := []struct {
		name string
		uc   HeartbeatGeneration
		ctx  context.Context
		id   string
	}{
		{name: "nil store", uc: HeartbeatGeneration{Clock: func() time.Time { return validTime }}, ctx: context.Background(), id: id},
		{name: "invalid id", uc: HeartbeatGeneration{Store: store, Clock: func() time.Time { return validTime }}, ctx: context.Background(), id: "bad"},
		{name: "zero time", uc: HeartbeatGeneration{Store: store, Clock: func() time.Time { return time.Time{} }}, ctx: context.Background(), id: id},
		{name: "out of range time", uc: HeartbeatGeneration{Store: store, Clock: func() time.Time { return time.Date(10000, 1, 1, 0, 0, 0, 0, time.UTC) }}, ctx: context.Background(), id: id},
		{name: "cancelled context", uc: HeartbeatGeneration{Store: store, Clock: func() time.Time { return validTime }}, ctx: cancelledHeartbeatContext(), id: id},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if err := tc.uc.Execute(tc.ctx, tc.id); err != domain.ErrGenerationHeartbeat {
				t.Fatalf("got %v, want fixed heartbeat error", err)
			}
		})
	}
	if storeCalls != 0 {
		t.Fatalf("invalid requests reached store %d times", storeCalls)
	}
	if err := (HeartbeatGeneration{Store: store, Clock: func() time.Time { return validTime }}).Execute(context.Background(), id); err != domain.ErrGenerationHeartbeat {
		t.Fatalf("store error was not mapped: %v", err)
	}
	if storeCalls != 1 {
		t.Fatalf("valid request reached store %d times, want 1", storeCalls)
	}
}

func cancelledHeartbeatContext() context.Context {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	return ctx
}
