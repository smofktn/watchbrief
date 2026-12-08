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

type GenerationCompletionDB interface {
	generated.DBTX
	BeginTx(context.Context, pgx.TxOptions) (pgx.Tx, error)
}

type GenerationCompletionStore struct{ db GenerationCompletionDB }

func NewGenerationCompletionStore(db GenerationCompletionDB) *GenerationCompletionStore {
	return &GenerationCompletionStore{db: db}
}

func (s *GenerationCompletionStore) CompleteGeneration(ctx context.Context, claim domain.GenerationClaim, result domain.GenerationResult, finishedAt time.Time) error {
	if s == nil || s.db == nil || ctx.Err() != nil || !domain.ValidIdentifier(claim.JobID) || !domain.ValidIdentifier(claim.AttemptID) ||
		result.ValidateForClaim(claim.InputSnapshot, claim.StartedAt, finishedAt) != nil {
		return domain.ErrGenerationCompletion
	}
	finishedAt = finishedAt.UTC().Truncate(time.Microsecond)
	tx, err := s.db.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if err != nil {
		return s.finishPersistenceFailure(ctx, claim, finishedAt)
	}
	q := generated.New(tx)
	lockedAttempt, err := q.LockGenerationAttemptCompletion(ctx, claim.AttemptID)
	if err != nil {
		_ = tx.Rollback(context.Background())
		return domain.ErrGenerationCompletion
	}
	lockedJob, err := q.LockGenerationJobCompletion(ctx, claim.JobID)
	if err != nil || lockedAttempt.GenerationJobID != claim.JobID {
		_ = tx.Rollback(context.Background())
		return domain.ErrGenerationCompletion
	}
	lockedAttemptStatus, lockedJobStatus := lockedAttempt.AttemptStatus, lockedJob.JobStatus
	lockedReportID, reportErr := q.GenerationCompletionReportID(ctx, claim.AttemptID)
	hasReport := reportErr == nil
	if reportErr != nil && !errors.Is(reportErr, pgx.ErrNoRows) {
		_ = tx.Rollback(context.Background())
		return domain.ErrGenerationCompletion
	}
	if lockedAttemptStatus == "succeeded" && lockedJobStatus == "succeeded" && hasReport && lockedReportID == result.ReportID {
		if tx.Commit(ctx) != nil {
			return s.resolveUnknownCommit(ctx, claim, result.ReportID, finishedAt)
		}
		return nil
	}
	if lockedAttemptStatus != "running" || lockedJobStatus != "running" || hasReport {
		_ = tx.Rollback(context.Background())
		return domain.ErrGenerationCompletionFinished
	}
	startedAt, queuedAt, heartbeatAt := lockedAttempt.StartedAt.Time.UTC(), lockedJob.QueuedAt.Time.UTC(), lockedAttempt.HeartbeatAt.Time.UTC()
	if !lockedAttempt.StartedAt.Valid || !lockedJob.QueuedAt.Valid || !lockedAttempt.HeartbeatAt.Valid || !claim.StartedAt.Equal(startedAt) ||
		finishedAt.Before(startedAt) || finishedAt.Before(heartbeatAt) || startedAt.Before(queuedAt) {
		_ = tx.Rollback(context.Background())
		return domain.ErrGenerationResult
	}
	stamp := pgtype.Timestamptz{Time: finishedAt, Valid: true}
	if err = insertGenerationResult(ctx, q, claim.AttemptID, result); err == nil {
		var affected int64
		affected, err = q.SucceedGenerationAttempt(ctx, generated.SucceedGenerationAttemptParams{AttemptID: claim.AttemptID, FinishedAt: stamp})
		if err == nil && affected != 1 {
			err = errors.New("state update failed")
		}
		if err == nil {
			affected, err = q.SucceedGenerationJob(ctx, claim.JobID)
			if err == nil && affected != 1 {
				err = errors.New("state update failed")
			}
		}
	}
	if err == nil {
		err = tx.Commit(ctx)
		if err == nil {
			return nil
		}
	}
	_ = tx.Rollback(context.Background())
	return s.resolveUnknownCommit(ctx, claim, result.ReportID, finishedAt)
}

func insertGenerationResult(ctx context.Context, q *generated.Queries, attemptID string, result domain.GenerationResult) error {
	if err := q.InsertGenerationReport(ctx, generated.InsertGenerationReportParams{
		ID: result.ReportID, GenerationAttemptID: attemptID, BodyMarkdown: result.BodyMarkdown,
		SummaryMarkdown: result.SummaryMarkdown, UpdatesStartedAt: pgtype.Timestamptz{Time: result.UpdatesStartedAt.UTC().Truncate(time.Microsecond), Valid: true},
	}); err != nil {
		return err
	}
	reportSourceIDs := make(map[string]string)
	for _, target := range result.Targets {
		if err := q.InsertGenerationTargetResult(ctx, generated.InsertGenerationTargetResultParams{
			ID: target.ID, ReportID: result.ReportID, TargetID: target.TargetID, TargetName: target.TargetName,
			DisplayOrder: target.DisplayOrder, Status: target.Status, AiSummaryMarkdown: target.AISummaryMarkdown,
		}); err != nil {
			return err
		}
		for _, source := range target.Sources {
			sourceID := pgtype.Text{String: source.SourceID, Valid: source.SourceID != ""}
			if err := q.InsertGenerationSource(ctx, generated.InsertGenerationSourceParams{
				ID: source.ID, ReportTargetResultID: target.ID, SourceID: sourceID, SourceKind: source.Kind, SourceName: source.Name, SourceUrl: source.URL,
			}); err != nil {
				return err
			}
			reportSourceIDs[source.ID] = source.ID
		}
		for _, failure := range target.SourceFailures {
			sourceID := pgtype.Text{String: failure.SourceID, Valid: failure.SourceID != ""}
			if err := q.InsertGenerationSourceFailure(ctx, generated.InsertGenerationSourceFailureParams{
				ID: failure.ID, ReportTargetResultID: target.ID, SourceID: sourceID, SourceKind: failure.Kind,
				SourceName: failure.Name, SourceUrl: failure.URL, Reason: failure.Reason,
			}); err != nil {
				return err
			}
		}
		for _, fact := range target.Facts {
			if err := q.InsertGenerationFact(ctx, generated.InsertGenerationFactParams{
				ID: fact.ID, ReportTargetResultID: target.ID, FactKind: fact.Kind, ContentMarkdown: fact.ContentMarkdown, DisplayOrder: fact.DisplayOrder,
			}); err != nil {
				return err
			}
			for _, link := range fact.Sources {
				if err := q.InsertGenerationFactSource(ctx, generated.InsertGenerationFactSourceParams{
					ID: link.ID, ReportFactID: fact.ID, ReportSourceID: reportSourceIDs[link.SourceID],
				}); err != nil {
					return err
				}
			}
		}
	}
	return nil
}

func (s *GenerationCompletionStore) resolveUnknownCommit(ctx context.Context, claim domain.GenerationClaim, reportID string, finishedAt time.Time) error {
	state, err := generated.New(s.db).ReadGenerationCompletion(ctx, generated.ReadGenerationCompletionParams{JobID: claim.JobID, AttemptID: claim.AttemptID})
	if err == nil && state.GenerationJobID == claim.JobID && state.AttemptStatus == "succeeded" && state.JobStatus == "succeeded" && state.ReportID.Valid && state.ReportID.String == reportID {
		return nil
	}
	return s.finishPersistenceFailure(ctx, claim, finishedAt)
}

func (s *GenerationCompletionStore) finishPersistenceFailure(ctx context.Context, claim domain.GenerationClaim, finishedAt time.Time) error {
	tx, err := s.db.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted})
	if err != nil {
		return domain.ErrGenerationCompletion
	}
	defer tx.Rollback(context.Background())
	q := generated.New(tx)
	attempt, err := q.LockGenerationAttemptCompletion(ctx, claim.AttemptID)
	if err != nil || attempt.GenerationJobID != claim.JobID || attempt.AttemptStatus != "running" || !attempt.HeartbeatAt.Valid || !attempt.StartedAt.Valid {
		return domain.ErrGenerationCompletion
	}
	job, err := q.LockGenerationJobCompletion(ctx, claim.JobID)
	if err != nil || job.JobStatus != "running" || !job.QueuedAt.Valid || finishedAt.Before(attempt.HeartbeatAt.Time) || attempt.StartedAt.Time.Before(job.QueuedAt.Time) {
		return domain.ErrGenerationCompletion
	}
	if _, err = q.GenerationCompletionReportID(ctx, claim.AttemptID); err == nil || !errors.Is(err, pgx.ErrNoRows) {
		return domain.ErrGenerationCompletion
	}
	stamp := pgtype.Timestamptz{Time: finishedAt.UTC().Truncate(time.Microsecond), Valid: true}
	changed, err := q.FailGenerationAttemptPersistence(ctx, generated.FailGenerationAttemptPersistenceParams{AttemptID: claim.AttemptID, FinishedAt: stamp})
	if err != nil || changed != 1 {
		return domain.ErrGenerationCompletion
	}
	changed, err = q.FailGenerationJobPersistence(ctx, claim.JobID)
	if err != nil || changed != 1 || tx.Commit(ctx) != nil {
		return domain.ErrGenerationCompletion
	}
	return domain.ErrGenerationCompletion
}
