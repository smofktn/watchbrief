package domain

import (
	"errors"
	"time"
)

var ErrGenerationEnqueue = errors.New("generation enqueue operation failed")

// GenerationEnqueue is internal input from a future schedule evaluator.
// The evaluator must select an eligible cron occurrence after activation.
type GenerationEnqueue struct {
	JobID, CollectionID, Version, ScheduleID string
	ScheduledAt                              time.Time
}

func (in GenerationEnqueue) ValidAt(at time.Time) bool {
	return ValidIdentifier(in.JobID) && ValidIdentifier(in.CollectionID) &&
		ValidIdentifier(in.ScheduleID) && ValidCollectionVersion(in.Version) &&
		validGenerationTime(at) && validGenerationTime(in.ScheduledAt) && !in.ScheduledAt.After(at)
}

func validGenerationTime(at time.Time) bool {
	return !at.IsZero() && at.Year() >= 1 && at.Year() <= 9999 && at.Equal(at.Truncate(time.Microsecond))
}

type EnqueuedGeneration struct {
	JobID                 string
	ScheduledAt, QueuedAt time.Time
	Recovered             bool
}
