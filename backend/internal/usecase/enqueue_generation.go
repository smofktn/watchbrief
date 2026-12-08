package usecase

import (
	"context"
	"time"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type GenerationEnqueueStore interface {
	EnqueueGeneration(context.Context, domain.GenerationEnqueue, time.Time) (*domain.EnqueuedGeneration, error)
}

type EnqueueGeneration struct {
	Store GenerationEnqueueStore
	Clock func() time.Time
}

func (uc EnqueueGeneration) Execute(ctx context.Context, in domain.GenerationEnqueue) (*domain.EnqueuedGeneration, error) {
	clock := uc.Clock
	if clock == nil {
		clock = time.Now
	}
	at := clock().UTC().Truncate(time.Microsecond)
	in.ScheduledAt = in.ScheduledAt.UTC()
	if uc.Store == nil || ctx.Err() != nil || !in.ValidAt(at) {
		return nil, domain.ErrGenerationEnqueue
	}
	result, err := uc.Store.EnqueueGeneration(ctx, in, at)
	if err != nil {
		return nil, domain.ErrGenerationEnqueue
	}
	return result, nil
}
