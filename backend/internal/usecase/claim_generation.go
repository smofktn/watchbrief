package usecase

import (
	"context"
	"errors"
	"github.com/smofktn/watchbrief/backend/internal/domain"
	"time"
)

type GenerationClaimStore interface {
	ClaimGeneration(context.Context, string, time.Time) (*domain.GenerationClaim, error)
}
type ClaimGeneration struct {
	Store GenerationClaimStore
	Clock func() time.Time
}

// Caller keeps attemptID across uncertain retries and serializes its execution.
func (uc ClaimGeneration) Execute(ctx context.Context, attemptID string) (*domain.GenerationClaim, error) {
	if ctx.Err() != nil || uc.Store == nil || !domain.ValidIdentifier(attemptID) {
		return nil, domain.ErrGenerationQueue
	}
	clock := uc.Clock
	if clock == nil {
		clock = time.Now
	}
	at := clock().UTC().Truncate(time.Microsecond)
	if at.IsZero() || at.Year() < 1 || at.Year() > 9999 {
		return nil, domain.ErrGenerationQueue
	}
	c, e := uc.Store.ClaimGeneration(ctx, attemptID, at)
	if errors.Is(e, domain.ErrGenerationClaimFinished) {
		return nil, domain.ErrGenerationClaimFinished
	}
	if e != nil {
		return nil, domain.ErrGenerationQueue
	}
	return c, nil
}
