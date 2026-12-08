package usecase

import (
	"context"
	"time"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type GenerationHeartbeatStore interface {
	UpdateGenerationHeartbeat(context.Context, string, time.Time) error
}

type HeartbeatGeneration struct {
	Store GenerationHeartbeatStore
	Clock func() time.Time
}

func (uc HeartbeatGeneration) Execute(ctx context.Context, attemptID string) error {
	if ctx.Err() != nil || uc.Store == nil || !domain.ValidIdentifier(attemptID) {
		return domain.ErrGenerationHeartbeat
	}
	clock := uc.Clock
	if clock == nil {
		clock = time.Now
	}
	beatAt := clock().UTC().Truncate(time.Microsecond)
	if beatAt.IsZero() || beatAt.Year() < 1 || beatAt.Year() > 9999 {
		return domain.ErrGenerationHeartbeat
	}
	if err := uc.Store.UpdateGenerationHeartbeat(ctx, attemptID, beatAt); err != nil {
		return domain.ErrGenerationHeartbeat
	}
	return nil
}
