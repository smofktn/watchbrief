package postgres

import (
	"context"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
	"github.com/smofktn/watchbrief/backend/internal/adapter/postgres/generated"
	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type GenerationFailureStore struct{ db GenerationQueueDB }

func NewGenerationFailureStore(db GenerationQueueDB) *GenerationFailureStore {
	return &GenerationFailureStore{db: db}
}

func (s *GenerationFailureStore) FailGeneration(ctx context.Context, jobID, attemptID, kind string, at time.Time) error {
	if s == nil || s.db == nil || ctx.Err() != nil || !domain.ValidIdentifier(jobID) || !domain.ValidIdentifier(attemptID) || !domain.ValidWorkerFailure(kind) {
		return domain.ErrGenerationFailure
	}
	at = at.UTC().Truncate(time.Microsecond)
	if at.IsZero() || at.Year() < 1 || at.Year() > 9999 {
		return domain.ErrGenerationFailure
	}
	tx, err := s.db.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if err != nil {
		return domain.ErrGenerationFailure
	}
	defer tx.Rollback(context.Background())
	q := generated.New(tx)
	a, err := q.LockGenerationAttemptFailure(ctx, attemptID)
	if err != nil || a.GenerationJobID != jobID {
		return domain.ErrGenerationFailure
	}
	j, err := q.LockGenerationJobCompletion(ctx, jobID)
	if err != nil {
		return domain.ErrGenerationFailure
	}
	if _, err = q.GenerationCompletionReportID(ctx, attemptID); !errors.Is(err, pgx.ErrNoRows) {
		return domain.ErrGenerationFailure
	}
	if a.Status == "failed" && j.JobStatus == "failed" && a.FailureType.Valid && a.FailureType.String == kind {
		if tx.Commit(ctx) != nil {
			return domain.ErrGenerationFailure
		}
		return nil
	}
	if a.Status != "running" || j.JobStatus != "running" || !a.StartedAt.Valid || !a.HeartbeatAt.Valid || !j.QueuedAt.Valid ||
		at.Before(a.HeartbeatAt.Time) || at.Before(a.StartedAt.Time) || a.StartedAt.Time.Before(j.QueuedAt.Time) {
		return domain.ErrGenerationFailure
	}
	rows, err := q.FailGenerationAttemptKnown(ctx, generated.FailGenerationAttemptKnownParams{
		AttemptID: attemptID, FailureType: pgtype.Text{String: kind, Valid: true}, FinishedAt: pgtype.Timestamptz{Time: at, Valid: true},
	})
	if err != nil || rows != 1 {
		return domain.ErrGenerationFailure
	}
	rows, err = q.FailGenerationJobPersistence(ctx, jobID)
	if err != nil || rows != 1 || tx.Commit(ctx) != nil {
		return domain.ErrGenerationFailure
	}
	return nil
}
