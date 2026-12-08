package usecase

import (
	"context"
	"time"

	"github.com/smofktn/watchbrief/backend/internal/domain"
	"github.com/smofktn/watchbrief/backend/internal/security/identifier"
)

type GenerationScheduleReader interface {
	ListEnabledGenerationSchedules(context.Context) ([]domain.GenerationSchedule, error)
}

type ScheduleGenerationJobs struct {
	Reader  GenerationScheduleReader
	Enqueue GenerationEnqueueStore
	Clock   func() time.Time
	NewID   func() (string, error)
}

func (uc ScheduleGenerationJobs) Execute(ctx context.Context, candidate time.Time) error {
	if ctx.Err() != nil || uc.Reader == nil || uc.Enqueue == nil {
		return domain.ErrGenerationScheduler
	}
	clock := uc.Clock
	if clock == nil {
		clock = time.Now
	}
	now := clock().UTC().Truncate(time.Microsecond)
	candidate = candidate.UTC()
	if !validScheduleCandidate(candidate, now) {
		return domain.ErrGenerationScheduler
	}

	schedules, err := uc.Reader.ListEnabledGenerationSchedules(ctx)
	if err != nil {
		return domain.ErrGenerationScheduler
	}
	newID := uc.NewID
	if newID == nil {
		newID = identifier.NewULID
	}
	enqueue := EnqueueGeneration{Store: uc.Enqueue, Clock: func() time.Time { return now }}
	failed := false
	for _, schedule := range schedules {
		if ctx.Err() != nil {
			return domain.ErrGenerationScheduler
		}
		matches, err := domain.CronMatchesAt(schedule.CronExpression, candidate)
		if err != nil {
			failed = true
			continue
		}
		if !matches {
			continue
		}
		jobID, err := newID()
		if err != nil || !domain.ValidIdentifier(jobID) {
			failed = true
			continue
		}
		input := domain.GenerationEnqueue{
			JobID: jobID, CollectionID: schedule.CollectionID, Version: schedule.Version,
			ScheduleID: schedule.ScheduleID, ScheduledAt: candidate,
		}
		if _, err := enqueue.Execute(ctx, input); err != nil {
			failed = true
		}
	}
	if failed {
		return domain.ErrGenerationScheduler
	}
	return nil
}

func validScheduleCandidate(candidate, now time.Time) bool {
	return !candidate.IsZero() && candidate.Year() >= 1 && candidate.Year() <= 9999 &&
		candidate.Second() == 0 && candidate.Nanosecond() == 0 && !candidate.After(now)
}
