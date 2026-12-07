package postgres

import (
	"bytes"
	"context"
	"errors"
	"strconv"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
	"github.com/smofktn/watchbrief/backend/internal/adapter/postgres/generated"
	"github.com/smofktn/watchbrief/backend/internal/domain"
)

func (s *UserStore) DeleteOwnedCollection(ctx context.Context, owner, id, key string, digest [32]byte, input domain.CollectionDeletion) error {
	beginner, ok := s.db.(interface {
		BeginTx(context.Context, pgx.TxOptions) (pgx.Tx, error)
	})
	if !ok {
		return domain.ErrCollectionStore
	}
	tx, err := beginner.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if err != nil {
		return domain.ErrCollectionStore
	}
	defer tx.Rollback(context.Background())
	q := generated.New(tx)
	if q.LockCollectionCreation(ctx, owner) != nil {
		return domain.ErrCollectionStore
	}
	// Check the tombstone before loading the deleted aggregate.
	saved, err := q.CollectionDeleteRequest(ctx, generated.CollectionDeleteRequestParams{UserID: owner, RequestKey: key})
	if err == nil {
		if saved.CollectionID != id || strconv.FormatInt(saved.ExpectedVersion, 10) != input.Version || !bytes.Equal(saved.InputDigest, digest[:]) {
			return domain.ErrCollectionDeleteRequestConflict
		}
		return nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return domain.ErrCollectionStore
	}
	// This row lock also conflicts with a concurrent Job FK's KEY SHARE.
	version, err := q.LockOwnedCollectionForDelete(ctx, generated.LockOwnedCollectionForDeleteParams{ID: id, UserID: owner})
	if errors.Is(err, pgx.ErrNoRows) {
		return domain.ErrResourceNotFound
	}
	if err != nil {
		return domain.ErrCollectionStore
	}
	expected, err := strconv.ParseInt(input.Version, 10, 64)
	if err != nil || expected < 1 {
		return domain.ErrInvalidIdentifier
	}
	if version != expected {
		return domain.ErrCollectionDeleteConflict
	}
	active, err := q.CollectionHasActiveJobs(ctx, pgtype.Text{String: id, Valid: true})
	if err != nil {
		return domain.ErrCollectionStore
	}
	if active {
		return domain.ErrCollectionHasActiveJobs
	}
	if q.RecordCollectionDelete(ctx, generated.RecordCollectionDeleteParams{UserID: owner, RequestKey: key, CollectionID: id, ExpectedVersion: expected, InputDigest: digest[:]}) != nil {
		return domain.ErrCollectionStore
	}
	count, err := q.DeleteOwnedCollection(ctx, generated.DeleteOwnedCollectionParams{ID: id, UserID: owner, Version: expected})
	if err != nil {
		return domain.ErrCollectionStore
	}
	if count != 1 {
		return domain.ErrCollectionDeleteConflict
	}
	if tx.Commit(ctx) != nil {
		return domain.ErrCollectionStore
	}
	return nil
}
