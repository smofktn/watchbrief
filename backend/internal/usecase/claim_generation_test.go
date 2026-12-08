package usecase

import (
	"context"
	"errors"
	"github.com/smofktn/watchbrief/backend/internal/domain"
	"testing"
	"time"
)

type claimStub struct {
	calls int
	at    time.Time
	key   string
	err   error
	claim *domain.GenerationClaim
}

func (s *claimStub) ClaimGeneration(_ context.Context, id string, at time.Time) (*domain.GenerationClaim, error) {
	s.calls++
	s.key = id
	s.at = at
	return s.claim, s.err
}
func TestClaimGenerationBoundary(t *testing.T) {
	const id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
	at := time.Date(2026, 12, 8, 9, 0, 0, 123456789, time.FixedZone("JST", 9*3600))
	s := &claimStub{}
	uc := ClaimGeneration{Store: s, Clock: func() time.Time { return at }}
	if _, e := uc.Execute(context.Background(), "bad"); e != domain.ErrGenerationQueue || s.calls != 0 {
		t.Fatal("invalid ID reached store")
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, e := uc.Execute(ctx, id); e != domain.ErrGenerationQueue || s.calls != 0 {
		t.Fatal("canceled request reached store")
	}
	c, e := uc.Execute(context.Background(), id)
	if e != nil || c != nil || s.key != id || !s.at.Equal(at.Truncate(time.Microsecond)) || s.at.Location() != time.UTC {
		t.Fatal("clock/key/no-work contract")
	}
	s.err = errors.New("private adapter cause")
	if _, e = uc.Execute(context.Background(), id); e != domain.ErrGenerationQueue {
		t.Fatal("adapter cause escaped")
	}
	s.err = domain.ErrGenerationClaimFinished
	if _, e = uc.Execute(context.Background(), id); e != domain.ErrGenerationClaimFinished {
		t.Fatal("finished claim lost")
	}
	s.err = nil
	s.claim = &domain.GenerationClaim{AttemptID: id, Recovered: true}
	c, e = uc.Execute(context.Background(), id)
	if e != nil || c == nil || !c.Recovered {
		t.Fatal("recovery lost")
	}
}
