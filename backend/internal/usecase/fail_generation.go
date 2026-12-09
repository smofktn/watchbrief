package usecase

import (
	"context"
	"time"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type GenerationFailureStore interface {
	FailGeneration(context.Context, string, string, string, time.Time) error
}

type FailGeneration struct {
	Store GenerationFailureStore
	Clock func() time.Time
}

func (uc FailGeneration) Execute(ctx context.Context, jobID, attemptID, kind string) error {
	if ctx.Err() != nil || uc.Store == nil || !domain.ValidIdentifier(jobID) || !domain.ValidIdentifier(attemptID) || !domain.ValidWorkerFailure(kind) {
		return domain.ErrGenerationFailure
	}
	clock := uc.Clock
	if clock == nil {
		clock = time.Now
	}
	at := clock().UTC().Truncate(time.Microsecond)
	if at.IsZero() || at.Year() < 1 || at.Year() > 9999 {
		return domain.ErrGenerationFailure
	}
	if uc.Store.FailGeneration(ctx, jobID, attemptID, kind, at) != nil {
		return domain.ErrGenerationFailure
	}
	return nil
}
