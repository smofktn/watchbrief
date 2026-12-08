package postgres

import (
	"context"
	"time"

	"github.com/jackc/pgx/v5/pgtype"
	"github.com/smofktn/watchbrief/backend/internal/adapter/postgres/generated"
	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type GenerationHeartbeatDB interface {
	generated.DBTX
}

type GenerationHeartbeatStore struct{ db GenerationHeartbeatDB }

func NewGenerationHeartbeatStore(db GenerationHeartbeatDB) *GenerationHeartbeatStore {
	return &GenerationHeartbeatStore{db: db}
}

func (s *GenerationHeartbeatStore) UpdateGenerationHeartbeat(ctx context.Context, attemptID string, at time.Time) error {
	if s == nil || s.db == nil || ctx.Err() != nil || !domain.ValidIdentifier(attemptID) || at.IsZero() || at.Year() < 1 || at.Year() > 9999 {
		return domain.ErrGenerationHeartbeat
	}
	rows, err := generated.New(s.db).UpdateGenerationHeartbeat(ctx, generated.UpdateGenerationHeartbeatParams{
		HeartbeatAt: pgtype.Timestamptz{Time: at.UTC().Truncate(time.Microsecond), Valid: true}, AttemptID: attemptID,
	})
	if err != nil || rows != 1 {
		return domain.ErrGenerationHeartbeat
	}
	return nil
}
