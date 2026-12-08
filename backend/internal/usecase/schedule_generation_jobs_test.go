package usecase

import (
	"context"
	"errors"
	"fmt"
	"testing"
	"time"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type scheduleReaderStub struct {
	schedules []domain.GenerationSchedule
	err       error
	calls     int
}

func (s *scheduleReaderStub) ListEnabledGenerationSchedules(context.Context) ([]domain.GenerationSchedule, error) {
	s.calls++
	return s.schedules, s.err
}

type scheduledEnqueueStub struct {
	inputs []domain.GenerationEnqueue
	clock  []time.Time
	errors map[string]error
}

func (s *scheduledEnqueueStub) EnqueueGeneration(_ context.Context, input domain.GenerationEnqueue, at time.Time) (*domain.EnqueuedGeneration, error) {
	s.inputs = append(s.inputs, input)
	s.clock = append(s.clock, at)
	if err := s.errors[input.CollectionID]; err != nil {
		return nil, err
	}
	return &domain.EnqueuedGeneration{JobID: input.JobID, ScheduledAt: input.ScheduledAt, QueuedAt: at}, nil
}

func TestScheduleGenerationJobsOnlyEnqueuesMatchingSchedules(t *testing.T) {
	candidate := time.Date(2025, time.July, 8, 15, 0, 0, 0, time.UTC) // JST Wednesday 00:00
	reader := &scheduleReaderStub{schedules: []domain.GenerationSchedule{
		{CollectionID: "01ARZ3NDEKTSV4RRFFQ69G5FAV", Version: "1", ScheduleID: "01ARZ3NDEKTSV4RRFFQ69G5FAW", CronExpression: "0 0 * * 3"},
		{CollectionID: "01ARZ3NDEKTSV4RRFFQ69G5FAX", Version: "2", ScheduleID: "01ARZ3NDEKTSV4RRFFQ69G5FAY", CronExpression: "1 0 * * 3"},
	}}
	enqueue := &scheduledEnqueueStub{}
	clock := candidate.Add(28 * time.Second)
	uc := ScheduleGenerationJobs{
		Reader: reader, Enqueue: enqueue, Clock: func() time.Time { return clock },
		NewID: func() (string, error) { return "01ARZ3NDEKTSV4RRFFQ69G5FAZ", nil },
	}
	if err := uc.Execute(context.Background(), candidate); err != nil {
		t.Fatalf("execute: %v", err)
	}
	if reader.calls != 1 || len(enqueue.inputs) != 1 {
		t.Fatalf("reader calls=%d enqueue calls=%d", reader.calls, len(enqueue.inputs))
	}
	got := enqueue.inputs[0]
	if got.JobID != "01ARZ3NDEKTSV4RRFFQ69G5FAZ" || got.CollectionID != reader.schedules[0].CollectionID ||
		got.Version != "1" || got.ScheduleID != reader.schedules[0].ScheduleID || !got.ScheduledAt.Equal(candidate) ||
		got.ScheduledAt.Location() != time.UTC || !enqueue.clock[0].Equal(clock.Truncate(time.Microsecond)) {
		t.Fatalf("unexpected enqueue input: %+v", got)
	}
}

func TestScheduleGenerationJobsContinuesAfterPerScheduleFailures(t *testing.T) {
	candidate := time.Date(2025, time.July, 8, 15, 0, 0, 0, time.UTC)
	reader := &scheduleReaderStub{schedules: []domain.GenerationSchedule{
		{CollectionID: "01ARZ3NDEKTSV4RRFFQ69G5FAV", Version: "1", ScheduleID: "01ARZ3NDEKTSV4RRFFQ69G5FAW", CronExpression: "bad expression"},
		{CollectionID: "01ARZ3NDEKTSV4RRFFQ69G5FAX", Version: "2", ScheduleID: "01ARZ3NDEKTSV4RRFFQ69G5FAY", CronExpression: "0 0 * * 3"},
		{CollectionID: "01ARZ3NDEKTSV4RRFFQ69G5FB0", Version: "3", ScheduleID: "01ARZ3NDEKTSV4RRFFQ69G5FB1", CronExpression: "0 0 * * 3"},
	}}
	enqueue := &scheduledEnqueueStub{errors: map[string]error{
		"01ARZ3NDEKTSV4RRFFQ69G5FB0": errors.New("private database cause"),
	}}
	nextID := 0
	uc := ScheduleGenerationJobs{
		Reader: reader, Enqueue: enqueue, Clock: func() time.Time { return candidate },
		NewID: func() (string, error) { nextID++; return fmt.Sprintf("%026d", nextID), nil },
	}
	err := uc.Execute(context.Background(), candidate)
	if err != domain.ErrGenerationScheduler || err.Error() != "generation scheduler operation failed" {
		t.Fatalf("unexpected error: %v", err)
	}
	if len(enqueue.inputs) != 2 || enqueue.inputs[0].CollectionID != reader.schedules[1].CollectionID || enqueue.inputs[1].CollectionID != reader.schedules[2].CollectionID {
		t.Fatalf("remaining schedules were not processed: %+v", enqueue.inputs)
	}
}

func TestScheduleGenerationJobsRejectsInvalidCandidateBeforeReading(t *testing.T) {
	now := time.Date(2025, time.July, 8, 15, 0, 30, 123, time.UTC)
	reader := &scheduleReaderStub{schedules: []domain.GenerationSchedule{}}
	uc := ScheduleGenerationJobs{
		Reader: reader, Enqueue: &scheduledEnqueueStub{}, Clock: func() time.Time { return now },
	}
	for _, candidate := range []time.Time{
		time.Time{}, now.Truncate(time.Minute).Add(time.Second), now.Truncate(time.Minute).Add(time.Minute),
	} {
		if err := uc.Execute(context.Background(), candidate); err != domain.ErrGenerationScheduler || reader.calls != 0 {
			t.Fatalf("invalid candidate reached reader: %v", candidate)
		}
	}
}

func TestScheduleGenerationJobsReadFailureAndCanceledContextDoNotEnqueue(t *testing.T) {
	candidate := time.Date(2025, time.July, 8, 15, 0, 0, 0, time.UTC)
	reader := &scheduleReaderStub{err: errors.New("private read cause")}
	enqueue := &scheduledEnqueueStub{}
	uc := ScheduleGenerationJobs{Reader: reader, Enqueue: enqueue, Clock: func() time.Time { return candidate }}
	if err := uc.Execute(context.Background(), candidate); err != domain.ErrGenerationScheduler || len(enqueue.inputs) != 0 {
		t.Fatal("reader failure escaped or enqueued work")
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := uc.Execute(ctx, candidate); err != domain.ErrGenerationScheduler || reader.calls != 1 || len(enqueue.inputs) != 0 {
		t.Fatal("canceled run reached reader or enqueue")
	}
}

func TestScheduleGenerationJobsRejectsInvalidGeneratedIDAndContinues(t *testing.T) {
	candidate := time.Date(2025, time.July, 8, 15, 0, 0, 0, time.UTC)
	reader := &scheduleReaderStub{schedules: []domain.GenerationSchedule{
		{CollectionID: "01ARZ3NDEKTSV4RRFFQ69G5FAV", Version: "1", ScheduleID: "01ARZ3NDEKTSV4RRFFQ69G5FAW", CronExpression: "0 0 * * 3"},
	}}
	enqueue := &scheduledEnqueueStub{}
	uc := ScheduleGenerationJobs{
		Reader: reader, Enqueue: enqueue, Clock: func() time.Time { return candidate },
		NewID: func() (string, error) { return "private invalid id", nil },
	}
	if err := uc.Execute(context.Background(), candidate); err != domain.ErrGenerationScheduler || len(enqueue.inputs) != 0 {
		t.Fatal("invalid generated ID reached enqueue")
	}
}
