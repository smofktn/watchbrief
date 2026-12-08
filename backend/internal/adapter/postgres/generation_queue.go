package postgres

import (
	"context"
	"encoding/json"
	"errors"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
	"github.com/smofktn/watchbrief/backend/internal/adapter/postgres/generated"
	"github.com/smofktn/watchbrief/backend/internal/domain"
	"time"
)

type GenerationQueueDB interface {
	BeginTx(context.Context, pgx.TxOptions) (pgx.Tx, error)
}
type GenerationQueueStore struct{ db GenerationQueueDB }

func NewGenerationQueueStore(db GenerationQueueDB) *GenerationQueueStore {
	return &GenerationQueueStore{db: db}
}
func generationClaim(r generated.ReadGenerationClaimRow, recovered bool) (*domain.GenerationClaim, error) {
	if r.JobStatus != "running" || r.AttemptStatus != "running" {
		return nil, domain.ErrGenerationClaimFinished
	}
	if !r.CollectionID.Valid {
		return nil, domain.ErrGenerationQueue
	}
	return &domain.GenerationClaim{JobID: r.JobID, AttemptID: r.AttemptID, UserID: r.UserID, CollectionID: r.CollectionID.String, CollectionName: r.CollectionName, InputSnapshot: append(json.RawMessage(nil), r.InputSnapshot...), ScheduledAt: r.ScheduledAt.Time.UTC(), QueuedAt: r.QueuedAt.Time.UTC(), StartedAt: r.StartedAt.Time.UTC(), Recovered: recovered}, nil
}
func (s *GenerationQueueStore) ClaimGeneration(ctx context.Context, id string, at time.Time) (*domain.GenerationClaim, error) {
	if s == nil || s.db == nil || ctx.Err() != nil || !domain.ValidIdentifier(id) || at.IsZero() {
		return nil, domain.ErrGenerationQueue
	}
	tx, e := s.db.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if e != nil {
		return nil, domain.ErrGenerationQueue
	}
	defer tx.Rollback(context.Background())
	q := generated.New(tx)
	if q.LockGenerationClaim(ctx, id) != nil {
		return nil, domain.ErrGenerationQueue
	}
	saved, e := q.ReadGenerationClaim(ctx, id)
	if e == nil {
		return generationClaim(saved, true)
	}
	if !errors.Is(e, pgx.ErrNoRows) {
		return nil, domain.ErrGenerationQueue
	}
	stamp := pgtype.Timestamptz{Time: at.UTC().Truncate(time.Microsecond), Valid: true}
	candidates, e := q.GenerationCandidateCollections(ctx, stamp)
	if e != nil {
		return nil, domain.ErrGenerationQueue
	}
	for _, c := range candidates {
		if !c.Valid {
			return nil, domain.ErrGenerationQueue
		}
		locked, e := q.TryGenerationCollectionLock(ctx, c.String)
		if e != nil {
			return nil, domain.ErrGenerationQueue
		}
		if !locked {
			continue
		}
		// New SQL snapshot after the Collection lock; do not bypass its locked oldest Job.
		job, e := q.LockGenerationCandidate(ctx, generated.LockGenerationCandidateParams{CollectionID: c, AsOf: stamp})
		if errors.Is(e, pgx.ErrNoRows) {
			continue
		}
		if e != nil {
			return nil, domain.ErrGenerationQueue
		}
		n, e := q.StartGenerationJob(ctx, job)
		if e != nil || n != 1 {
			return nil, domain.ErrGenerationQueue
		}
		if q.CreateGenerationAttempt(ctx, generated.CreateGenerationAttemptParams{ID: id, GenerationJobID: job, StartedAt: stamp}) != nil {
			return nil, domain.ErrGenerationQueue
		}
		saved, e = q.ReadGenerationClaim(ctx, id)
		if e != nil {
			return nil, domain.ErrGenerationQueue
		}
		claim, e := generationClaim(saved, false)
		if e != nil {
			return nil, e
		}
		if tx.Commit(ctx) != nil {
			return nil, domain.ErrGenerationQueue
		}
		return claim, nil
	}
	return nil, nil
}
