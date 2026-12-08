package postgres

import (
	"context"
	"strconv"

	"github.com/smofktn/watchbrief/backend/internal/adapter/postgres/generated"
	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type GenerationScheduleDB interface {
	generated.DBTX
}

type GenerationScheduleStore struct{ db GenerationScheduleDB }

func NewGenerationScheduleStore(db GenerationScheduleDB) *GenerationScheduleStore {
	return &GenerationScheduleStore{db: db}
}

func (s *GenerationScheduleStore) ListEnabledGenerationSchedules(ctx context.Context) ([]domain.GenerationSchedule, error) {
	if s == nil || s.db == nil || ctx.Err() != nil {
		return nil, domain.ErrGenerationScheduler
	}
	rows, err := generated.New(s.db).ListEnabledGenerationSchedules(ctx)
	if err != nil {
		return nil, domain.ErrGenerationScheduler
	}
	values := make([]domain.GenerationSchedule, 0, len(rows))
	for _, row := range rows {
		version := strconv.FormatInt(row.Version, 10)
		if !domain.ValidIdentifier(row.CollectionID) || !domain.ValidIdentifier(row.ScheduleID) || !domain.ValidCollectionVersion(version) {
			return nil, domain.ErrGenerationScheduler
		}
		values = append(values, domain.GenerationSchedule{
			CollectionID: row.CollectionID, Version: version,
			ScheduleID: row.ScheduleID, CronExpression: row.CronExpression,
		})
	}
	return values, nil
}
