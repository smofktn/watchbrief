package usecase

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type enqueueStub struct {
	calls int
	at    time.Time
	err   error
}

func (s *enqueueStub) EnqueueGeneration(_ context.Context, in domain.GenerationEnqueue, at time.Time) (*domain.EnqueuedGeneration, error) {
	s.calls++
	s.at = at
	if s.err != nil {
		return nil, s.err
	}
	return &domain.EnqueuedGeneration{JobID: in.JobID, ScheduledAt: in.ScheduledAt, QueuedAt: at}, nil
}

func TestEnqueueGenerationBoundary(t *testing.T) {
	const id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
	at := time.Date(2026, 12, 8, 9, 0, 0, 123456789, time.FixedZone("JST", 9*3600))
	input := domain.GenerationEnqueue{JobID: id, CollectionID: id, ScheduleID: id, Version: "1", ScheduledAt: at.Truncate(time.Minute)}
	store := &enqueueStub{}
	uc := EnqueueGeneration{Store: store, Clock: func() time.Time { return at }}
	for _, mutate := range []func(*domain.GenerationEnqueue){
		func(i *domain.GenerationEnqueue) { i.JobID = "private invalid input" },
		func(i *domain.GenerationEnqueue) { i.CollectionID = "bad" },
		func(i *domain.GenerationEnqueue) { i.ScheduleID = "bad" },
		func(i *domain.GenerationEnqueue) { i.Version = "01" },
		func(i *domain.GenerationEnqueue) { i.ScheduledAt = at.Add(time.Hour) },
		func(i *domain.GenerationEnqueue) { i.ScheduledAt = time.Time{} },
		func(i *domain.GenerationEnqueue) { i.ScheduledAt = at.Add(-time.Second) },
	} {
		in := input
		mutate(&in)
		if out, err := uc.Execute(context.Background(), in); err != domain.ErrGenerationEnqueue || out != nil || store.calls != 0 {
			t.Fatal("invalid request reached store")
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, err := uc.Execute(ctx, input); err != domain.ErrGenerationEnqueue || store.calls != 0 {
		t.Fatal("canceled request reached store")
	}
	out, err := uc.Execute(context.Background(), input)
	if err != nil || out == nil || out.JobID != id || out.ScheduledAt.Location() != time.UTC || store.at.Location() != time.UTC || !store.at.Equal(at.Truncate(time.Microsecond)) {
		t.Fatal("clock/identity contract")
	}
	store.err = errors.New("private database cause")
	if out, err = uc.Execute(context.Background(), input); err != domain.ErrGenerationEnqueue || out != nil {
		t.Fatal("private cause escaped")
	}
	uc.Store = nil
	if _, err = uc.Execute(context.Background(), input); err != domain.ErrGenerationEnqueue {
		t.Fatal("nil store accepted")
	}
}
