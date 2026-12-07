package postgres

import (
	"bytes"
	"context"
	"errors"
	"math"
	"strconv"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgtype"
	"github.com/smofktn/watchbrief/backend/internal/adapter/postgres/generated"
	"github.com/smofktn/watchbrief/backend/internal/domain"
	"github.com/smofktn/watchbrief/backend/internal/security/identifier"
)

func (s *UserStore) UpdateOwnedCollection(ctx context.Context, owner, id, key string, digest [32]byte, input domain.CollectionUpdate) (domain.CollectionUpdateResult, error) {
	var empty domain.CollectionUpdateResult
	beginner, ok := s.db.(interface {
		BeginTx(context.Context, pgx.TxOptions) (pgx.Tx, error)
	})
	if !ok {
		return empty, domain.ErrCollectionStore
	}
	tx, err := beginner.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if err != nil {
		return empty, domain.ErrCollectionStore
	}
	defer tx.Rollback(context.Background())
	q := generated.New(tx)
	// Share the existing per-owner creation lock: request keys across different
	// Collections cannot race, and creation order remains unchanged.
	if q.LockCollectionCreation(ctx, owner) != nil {
		return empty, domain.ErrCollectionStore
	}
	state, err := q.CollectionUpdateState(ctx, generated.CollectionUpdateStateParams{ID: id, UserID: owner})
	if errors.Is(err, pgx.ErrNoRows) {
		return empty, domain.ErrResourceNotFound
	}
	if err != nil {
		return empty, domain.ErrCollectionStore
	}
	saved, err := q.CollectionUpdateRequest(ctx, generated.CollectionUpdateRequestParams{UserID: owner, RequestKey: key})
	if err == nil {
		if !saved.CollectionID.Valid || saved.CollectionID.String != id || !bytes.Equal(saved.InputDigest, digest[:]) {
			return empty, domain.ErrUpdateRequestConflict
		}
		return domain.CollectionUpdateResult{ID: id, Version: strconv.FormatInt(saved.ResultVersion, 10)}, nil
	}
	if !errors.Is(err, pgx.ErrNoRows) {
		return empty, domain.ErrCollectionStore
	}
	if state.Enabled && !input.StateOnly {
		return empty, domain.ErrCollectionNotStopped
	}
	expected, err := strconv.ParseInt(input.Version, 10, 64)
	if err != nil || expected < 1 {
		return empty, domain.ErrInvalidIdentifier
	}
	if state.Version != expected {
		return empty, domain.ErrUpdateConflict
	}
	finish := func(version int64) (domain.CollectionUpdateResult, error) {
		if q.RecordCollectionUpdate(ctx, generated.RecordCollectionUpdateParams{UserID: owner, RequestKey: key, CollectionID: pgtype.Text{String: id, Valid: true}, InputDigest: digest[:], ResultVersion: version}) != nil {
			return empty, domain.ErrCollectionStore
		}
		if tx.Commit(ctx) != nil {
			return empty, domain.ErrCollectionStore
		}
		return domain.CollectionUpdateResult{ID: id, Version: strconv.FormatInt(version, 10)}, nil
	}
	ensureReady := func() error {
		ready, err := q.CollectionActivationState(ctx, id)
		if err != nil {
			return domain.ErrCollectionStore
		}
		if !ready.HasEnabledTarget || !ready.HasSchedule {
			return domain.ErrCollectionNotReady
		}
		return nil
	}
	if input.StateOnly {
		if *input.Enabled {
			if err := ensureReady(); err != nil {
				return empty, err
			}
		}
		version, err := q.SetOwnedCollectionEnabled(ctx, generated.SetOwnedCollectionEnabledParams{ID: id, UserID: owner, Version: expected, Enabled: *input.Enabled, IncrementVersion: true})
		if errors.Is(err, pgx.ErrNoRows) {
			return empty, domain.ErrUpdateConflict
		}
		if err != nil {
			return empty, domain.ErrCollectionStore
		}
		return finish(version)
	}
	deletedTargets := make(map[string]bool, len(input.DeleteTargetIDs))
	for _, targetID := range input.DeleteTargetIDs {
		deletedTargets[targetID] = true
	}
	var currentTargets []generated.CollectionTargetOrderRow
	if input.TargetOrder != nil {
		currentTargets, err = q.CollectionTargetOrder(ctx, id)
		if err != nil {
			return empty, domain.ErrCollectionStore
		}
		remaining := currentTargets[:0]
		for _, target := range currentTargets {
			if !deletedTargets[target.ID] {
				remaining = append(remaining, target)
			}
		}
		currentTargets = remaining
		current := make(map[string]bool, len(currentTargets))
		for _, target := range currentTargets {
			current[target.ID] = true
		}
		seen := make(map[string]bool, len(currentTargets))
		for _, item := range *input.TargetOrder {
			if item.ID == nil {
				continue
			}
			if !current[*item.ID] {
				return empty, domain.ErrUpdateConflict
			}
			seen[*item.ID] = true
		}
		if len(seen) != len(current) {
			return empty, domain.ErrUpdateConflict
		}
	}
	days := pgtype.Int4{}
	if input.InitialLookbackDays != nil {
		days = pgtype.Int4{Int32: *input.InitialLookbackDays, Valid: true}
	}
	version, err := q.UpdateOwnedCollection(ctx, generated.UpdateOwnedCollectionParams{
		ID: id, UserID: owner, Name: input.Name, ResearchInstruction: input.ResearchInstruction,
		InitialLookbackMode: input.InitialLookbackMode, InitialLookbackDays: days, Version: expected,
	})
	if errors.Is(err, pgx.ErrNoRows) {
		return empty, domain.ErrUpdateConflict
	}
	if err != nil {
		return empty, domain.ErrCollectionStore
	}

	// Explicit child deletions run before the parent CASCADE. Delete parents
	// before appending targets so removed order values cannot affect allocation.
	for _, sourceID := range input.DeleteSourceIDs {
		_, err := q.DeleteCollectionSource(ctx, generated.DeleteCollectionSourceParams{ID: sourceID, CollectionID: id})
		if errors.Is(err, pgx.ErrNoRows) {
			return empty, domain.ErrResourceNotFound
		}
		if err != nil {
			return empty, domain.ErrCollectionStore
		}
	}
	for _, targetID := range input.DeleteTargetIDs {
		_, err := q.DeleteCollectionTarget(ctx, generated.DeleteCollectionTargetParams{ID: targetID, CollectionID: id})
		if errors.Is(err, pgx.ErrNoRows) {
			return empty, domain.ErrResourceNotFound
		}
		if err != nil {
			return empty, domain.ErrCollectionStore
		}
	}
	newTargetIDs := map[string]string{}
	newTargetOrderIDs := make([]string, 0, len(input.Targets))
	for _, target := range input.Targets {
		if target.ID != nil {
			var updateErr error
			if target.Enabled == nil {
				_, updateErr = q.UpdateCollectionTarget(ctx, generated.UpdateCollectionTargetParams{ID: *target.ID, CollectionID: id, Name: target.Name, Instruction: target.Instruction})
			} else {
				_, updateErr = q.UpdateCollectionTargetWithEnabled(ctx, generated.UpdateCollectionTargetWithEnabledParams{ID: *target.ID, CollectionID: id, Name: target.Name, Instruction: target.Instruction, Enabled: *target.Enabled})
			}
			if errors.Is(updateErr, pgx.ErrNoRows) {
				return empty, domain.ErrResourceNotFound
			}
			if updateErr != nil {
				return empty, domain.ErrCollectionStore
			}
		} else {
			targetID, err := identifier.NewULID()
			if err != nil {
				return empty, domain.ErrCollectionStore
			}
			var appendErr error
			if input.TargetOrder == nil {
				appendErr = q.AppendCollectionTarget(ctx, generated.AppendCollectionTargetParams{ID: targetID, CollectionID: id, Name: target.Name, Instruction: target.Instruction})
			} else {
				appendErr = q.AppendCollectionTargetForOrder(ctx, generated.AppendCollectionTargetForOrderParams{ID: targetID, CollectionID: id, Name: target.Name, Instruction: target.Instruction})
				if target.ClientKey == nil {
					return empty, domain.ErrInvalidIdentifier
				}
				newTargetIDs[*target.ClientKey] = targetID
				newTargetOrderIDs = append(newTargetOrderIDs, targetID)
			}
			if appendErr != nil {
				return empty, domain.ErrCollectionStore
			}
		}
	}
	if input.TargetOrder != nil {
		orderedIDs := make([]string, 0, len(*input.TargetOrder))
		for _, item := range *input.TargetOrder {
			if item.ID != nil {
				orderedIDs = append(orderedIDs, *item.ID)
			} else {
				newID, exists := newTargetIDs[*item.ClientKey]
				if !exists {
					return empty, domain.ErrInvalidIdentifier
				}
				orderedIDs = append(orderedIDs, newID)
			}
		}
		appendOnly := len(newTargetOrderIDs) > 0 && len(orderedIDs) == len(currentTargets)+len(newTargetOrderIDs)
		if appendOnly {
			for index, current := range currentTargets {
				if orderedIDs[index] != current.ID {
					appendOnly = false
					break
				}
			}
			if appendOnly {
				for index, newID := range newTargetOrderIDs {
					if orderedIDs[len(currentTargets)+index] != newID {
						appendOnly = false
						break
					}
				}
			}
		}
		reorder := len(newTargetOrderIDs) == 0 && len(orderedIDs) == len(currentTargets)
		if reorder {
			for index, current := range currentTargets {
				if orderedIDs[index] != current.ID {
					reorder = false
					break
				}
			}
		}
		setOrder := func(targetID string, position int32) error {
			return q.SetCollectionTargetOrder(ctx, generated.SetCollectionTargetOrderParams{ID: targetID, CollectionID: id, DisplayOrder: position})
		}
		if appendOnly {
			maxOrder := int64(-1)
			if len(currentTargets) > 0 {
				maxOrder = int64(currentTargets[0].DisplayOrder)
				for _, current := range currentTargets[1:] {
					if int64(current.DisplayOrder) > maxOrder {
						maxOrder = int64(current.DisplayOrder)
					}
				}
			}
			if maxOrder+int64(len(newTargetOrderIDs)) <= math.MaxInt32 {
				for index, targetID := range newTargetOrderIDs {
					if setOrder(targetID, int32(maxOrder+int64(index)+1)) != nil {
						return empty, domain.ErrCollectionStore
					}
				}
			} else {
				for position, targetID := range orderedIDs {
					if setOrder(targetID, int32(position)) != nil {
						return empty, domain.ErrCollectionStore
					}
				}
			}
		} else if !reorder {
			for position, targetID := range orderedIDs {
				if setOrder(targetID, int32(position)) != nil {
					return empty, domain.ErrCollectionStore
				}
			}
		}
	}
	for _, source := range input.Sources {
		if _, err := q.CollectionSourceTarget(ctx, generated.CollectionSourceTargetParams{ID: source.WatchTargetID, CollectionID: id}); errors.Is(err, pgx.ErrNoRows) {
			return empty, domain.ErrResourceNotFound
		} else if err != nil {
			return empty, domain.ErrCollectionStore
		}
		if source.ID != nil {
			_, err := q.UpdateCollectionSource(ctx, generated.UpdateCollectionSourceParams{ID: *source.ID, WatchTargetID: source.WatchTargetID, Name: source.Name, Url: source.URL, Instruction: source.Instruction})
			if errors.Is(err, pgx.ErrNoRows) {
				return empty, domain.ErrResourceNotFound
			}
			if err != nil {
				return empty, domain.ErrCollectionStore
			}
		} else {
			sourceID, err := identifier.NewULID()
			if err != nil {
				return empty, domain.ErrCollectionStore
			}
			if q.AppendCollectionSource(ctx, generated.AppendCollectionSourceParams{ID: sourceID, WatchTargetID: source.WatchTargetID, Name: source.Name, Url: source.URL, Instruction: source.Instruction}) != nil {
				return empty, domain.ErrCollectionStore
			}
		}
	}
	if input.Schedule != nil {
		schedule := input.Schedule
		if schedule.ID == nil {
			_, err := q.CollectionScheduleID(ctx, id)
			if err == nil {
				return empty, domain.ErrUpdateConflict
			}
			if !errors.Is(err, pgx.ErrNoRows) {
				return empty, domain.ErrCollectionStore
			}
			scheduleID, err := identifier.NewULID()
			if err != nil {
				return empty, domain.ErrCollectionStore
			}
			if q.AppendCollectionSchedule(ctx, generated.AppendCollectionScheduleParams{ID: scheduleID, CollectionID: id, CronExpression: schedule.CronExpression}) != nil {
				return empty, domain.ErrCollectionStore
			}
		} else {
			_, err := q.UpdateCollectionSchedule(ctx, generated.UpdateCollectionScheduleParams{ID: *schedule.ID, CollectionID: id, CronExpression: schedule.CronExpression})
			if errors.Is(err, pgx.ErrNoRows) {
				return empty, domain.ErrResourceNotFound
			}
			if err != nil {
				return empty, domain.ErrCollectionStore
			}
		}
	}
	if input.DeleteScheduleID != nil {
		_, err := q.DeleteCollectionSchedule(ctx, generated.DeleteCollectionScheduleParams{ID: *input.DeleteScheduleID, CollectionID: id})
		if errors.Is(err, pgx.ErrNoRows) {
			return empty, domain.ErrResourceNotFound
		}
		if err != nil {
			return empty, domain.ErrCollectionStore
		}
	}
	if input.Enabled != nil && *input.Enabled {
		if err := ensureReady(); err != nil {
			return empty, err
		}
		if _, err := q.SetOwnedCollectionEnabled(ctx, generated.SetOwnedCollectionEnabledParams{ID: id, UserID: owner, Version: version, Enabled: true, IncrementVersion: false}); err != nil {
			return empty, domain.ErrCollectionStore
		}
	}
	return finish(version)
}
