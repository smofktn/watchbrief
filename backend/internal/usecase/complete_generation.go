package usecase

import (
	"context"
	"time"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type GenerationCompletionStore interface {
	CompleteGeneration(context.Context, domain.GenerationClaim, domain.GenerationResult, time.Time) error
}

type CompleteGeneration struct {
	Store GenerationCompletionStore
	Clock func() time.Time
}

func (uc CompleteGeneration) Execute(ctx context.Context, claim domain.GenerationClaim, result domain.GenerationResult) error {
	if ctx.Err() != nil || uc.Store == nil || !domain.ValidIdentifier(claim.JobID) || !domain.ValidIdentifier(claim.AttemptID) ||
		claim.StartedAt.IsZero() || len(claim.InputSnapshot) == 0 {
		return domain.ErrGenerationCompletion
	}
	clock := uc.Clock
	if clock == nil {
		clock = time.Now
	}
	finished := clock().UTC().Truncate(time.Microsecond)
	if finished.Year() < 1 || finished.Year() > 9999 || result.ValidateForClaim(claim.InputSnapshot, claim.StartedAt, finished) != nil {
		return domain.ErrGenerationResult
	}
	if err := uc.Store.CompleteGeneration(ctx, claim, result, finished); err != nil {
		if err == domain.ErrGenerationCompletionFinished {
			return err
		}
		return domain.ErrGenerationCompletion
	}
	return nil
}
