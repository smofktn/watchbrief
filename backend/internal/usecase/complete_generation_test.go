package usecase

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"testing"
	"time"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type completionStoreStub struct {
	calls    int
	claim    domain.GenerationClaim
	result   domain.GenerationResult
	finished time.Time
	err      error
}

func (s *completionStoreStub) CompleteGeneration(_ context.Context, claim domain.GenerationClaim, result domain.GenerationResult, finished time.Time) error {
	s.calls++
	s.claim, s.result, s.finished = claim, result, finished
	return s.err
}

func completionTestID(n int) string { return fmt.Sprintf("%026d", n) }

func completionTestInput(t *testing.T) (domain.GenerationClaim, domain.GenerationResult, time.Time) {
	t.Helper()
	collection := domain.Collection{
		CollectionSummary:   domain.CollectionSummary{ID: completionTestID(1), Name: "collection", Enabled: true},
		ResearchInstruction: "instructions", InitialLookbackMode: "ai",
		Targets: []domain.WatchTarget{{ID: completionTestID(2), Name: "target", Enabled: true, Sources: []domain.InformationSource{{ID: completionTestID(3), Name: "source", URL: "https://example.com/"}}}},
	}
	snapshot, err := domain.BuildGenerationSnapshot(collection)
	if err != nil {
		t.Fatal("snapshot fixture invalid")
	}
	started := time.Date(2026, 12, 8, 9, 0, 0, 0, time.UTC)
	result := domain.GenerationResult{
		ReportID: completionTestID(10), BodyMarkdown: "# Report", UpdatesStartedAt: started,
		Targets: []domain.GenerationTargetResult{{
			ID: completionTestID(11), TargetID: completionTestID(2), TargetName: "target", Status: "重要な変化なし",
			Sources: []domain.GenerationSource{{ID: completionTestID(12), SourceID: completionTestID(3), Kind: "registered", Name: "source", URL: "https://example.com/"}},
			Facts:   []domain.GenerationFact{{ID: completionTestID(13), Kind: "current_state", ContentMarkdown: "current", Sources: []domain.GenerationFactSource{{ID: completionTestID(14), SourceID: completionTestID(12)}}}},
		}},
	}
	claim := domain.GenerationClaim{JobID: completionTestID(20), AttemptID: completionTestID(21), StartedAt: started, InputSnapshot: snapshot}
	return claim, result, started
}

func TestCompleteGenerationValidatesAndPassesFixedTime(t *testing.T) {
	claim, result, started := completionTestInput(t)
	store := &completionStoreStub{}
	clock := started.Add(time.Second + 1234*time.Nanosecond)
	uc := CompleteGeneration{Store: store, Clock: func() time.Time { return clock }}
	if err := uc.Execute(context.Background(), claim, result); err != nil {
		t.Fatalf("complete: %v", err)
	}
	if store.calls != 1 || store.claim.AttemptID != claim.AttemptID || store.result.ReportID != result.ReportID ||
		!store.finished.Equal(clock.Truncate(time.Microsecond)) || store.finished.Location() != time.UTC {
		t.Fatal("completion boundary changed identity, result, or clock")
	}
}

func TestCompleteGenerationRejectsInvalidInputBeforeStore(t *testing.T) {
	claim, result, started := completionTestInput(t)
	store := &completionStoreStub{}
	uc := CompleteGeneration{Store: store, Clock: func() time.Time { return started.Add(time.Second) }}
	bad, _ := json.Marshal(map[string]any{"secret_marker": "must not escape"})
	claim.InputSnapshot = bad
	if err := uc.Execute(context.Background(), claim, result); err != domain.ErrGenerationResult || store.calls != 0 {
		t.Fatal("invalid snapshot reached persistence")
	}
	claim, result, _ = completionTestInput(t)
	result.BodyMarkdown = ""
	if err := uc.Execute(context.Background(), claim, result); err != domain.ErrGenerationResult || store.calls != 0 {
		t.Fatal("invalid result reached persistence")
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if err := uc.Execute(ctx, claim, result); err != domain.ErrGenerationCompletion || store.calls != 0 {
		t.Fatal("canceled context reached persistence")
	}
}

func TestCompleteGenerationHidesStoreErrors(t *testing.T) {
	claim, result, started := completionTestInput(t)
	store := &completionStoreStub{err: errors.New("private database cause")}
	uc := CompleteGeneration{Store: store, Clock: func() time.Time { return started.Add(time.Second) }}
	if err := uc.Execute(context.Background(), claim, result); err != domain.ErrGenerationCompletion || err.Error() != "generation completion failed" {
		t.Fatalf("store error escaped: %v", err)
	}
	store.err = domain.ErrGenerationCompletionFinished
	if err := uc.Execute(context.Background(), claim, result); err != domain.ErrGenerationCompletionFinished {
		t.Fatal("terminal state error was hidden")
	}
}
