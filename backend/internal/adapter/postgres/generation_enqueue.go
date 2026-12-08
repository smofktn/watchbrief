package postgres

import (
	"context"
	"encoding/json"
	"errors"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
	"github.com/smofktn/watchbrief/backend/internal/adapter/postgres/generated"
	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type GenerationEnqueueDB interface {
	BeginTx(context.Context, pgx.TxOptions) (pgx.Tx, error)
}

type GenerationEnqueueStore struct{ db GenerationEnqueueDB }

func NewGenerationEnqueueStore(db GenerationEnqueueDB) *GenerationEnqueueStore {
	return &GenerationEnqueueStore{db: db}
}

func (s *GenerationEnqueueStore) EnqueueGeneration(ctx context.Context, in domain.GenerationEnqueue, at time.Time) (*domain.EnqueuedGeneration, error) {
	if s == nil || s.db == nil || ctx.Err() != nil || !in.ValidAt(at) {
		return nil, domain.ErrGenerationEnqueue
	}
	tx, err := s.db.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if err != nil {
		return nil, domain.ErrGenerationEnqueue
	}
	defer tx.Rollback(context.Background())
	q := generated.New(tx)
	owner, err := q.GenerationCollectionOwner(ctx, in.CollectionID)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil || q.LockCollectionCreation(ctx, owner) != nil {
		return nil, domain.ErrGenerationEnqueue
	}
	// All application settings writes and deletion share this owner lock.
	// Re-read after acquisition: the first read may predate a concurrent delete.
	currentOwner, err := q.GenerationCollectionOwner(ctx, in.CollectionID)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil || currentOwner != owner {
		return nil, domain.ErrGenerationEnqueue
	}
	stamp := pgtype.Timestamptz{Time: in.ScheduledAt.UTC(), Valid: true}
	saved, err := q.ReadEnqueuedGeneration(ctx, generated.ReadEnqueuedGenerationParams{
		CollectionID: pgtype.Text{String: in.CollectionID, Valid: true}, ScheduledAt: stamp,
	})
	if err == nil {
		return &domain.EnqueuedGeneration{JobID: saved.ID, ScheduledAt: saved.ScheduledAt.Time.UTC(), QueuedAt: saved.QueuedAt.Time.UTC(), Recovered: true}, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return nil, domain.ErrGenerationEnqueue
	}
	document, err := q.OwnedCollectionDocument(ctx, generated.OwnedCollectionDocumentParams{ID: in.CollectionID, UserID: owner})
	if err != nil {
		return nil, domain.ErrGenerationEnqueue
	}
	var collection domain.Collection
	if json.Unmarshal(document, &collection) != nil {
		return nil, domain.ErrGenerationEnqueue
	}
	if !collection.Enabled || collection.Version != in.Version || collection.Schedule == nil || collection.Schedule.ID != in.ScheduleID {
		return nil, nil
	}
	snapshot, err := domain.BuildGenerationSnapshot(collection)
	if err != nil {
		return nil, domain.ErrGenerationEnqueue
	}
	err = q.InsertEnqueuedGeneration(ctx, generated.InsertEnqueuedGenerationParams{
		ID: in.JobID, UserID: owner, CollectionID: pgtype.Text{String: in.CollectionID, Valid: true},
		CollectionName: collection.Name, InputSnapshot: snapshot, ScheduledAt: stamp,
		QueuedAt: pgtype.Timestamptz{Time: at.UTC(), Valid: true},
	})
	if err != nil || tx.Commit(ctx) != nil {
		return nil, domain.ErrGenerationEnqueue
	}
	return &domain.EnqueuedGeneration{JobID: in.JobID, ScheduledAt: in.ScheduledAt.UTC(), QueuedAt: at.UTC()}, nil
}
