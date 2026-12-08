package domain

import "errors"

var ErrGenerationScheduler = errors.New("generation scheduler operation failed")

// GenerationSchedule is the current schedule input read by the Scheduler.
type GenerationSchedule struct {
	CollectionID, Version, ScheduleID, CronExpression string
}
