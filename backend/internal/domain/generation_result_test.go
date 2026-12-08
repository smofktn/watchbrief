package domain

import (
	"fmt"
	"testing"
	"time"
)

func generationResultTestID(n int) string { return fmt.Sprintf("%026d", n) }

func generationResultFixture(t *testing.T) ([]byte, GenerationResult, time.Time) {
	t.Helper()
	collection := Collection{
		CollectionSummary:   CollectionSummary{ID: generationResultTestID(1), Name: "collection", Enabled: true},
		ResearchInstruction: "instructions", InitialLookbackMode: "ai",
		Targets: []WatchTarget{{ID: generationResultTestID(2), Name: "target", Enabled: true, Sources: []InformationSource{{
			ID: generationResultTestID(3), Name: "registered source", URL: "https://example.com/", Instruction: "",
		}}}},
	}
	snapshot, err := BuildGenerationSnapshot(collection)
	if err != nil {
		t.Fatal("snapshot fixture invalid")
	}
	started := time.Date(2026, time.December, 8, 9, 0, 0, 0, time.UTC)
	result := GenerationResult{
		ReportID: generationResultTestID(10), BodyMarkdown: "# Report\n\nSynthetic content", SummaryMarkdown: "Synthetic summary",
		UpdatesStartedAt: started.Add(-24 * time.Hour),
		Targets: []GenerationTargetResult{{
			ID: generationResultTestID(11), TargetID: generationResultTestID(2), TargetName: "target", Status: "重要な変化なし",
			Sources: []GenerationSource{{ID: generationResultTestID(12), SourceID: generationResultTestID(3), Kind: "registered", Name: "registered source", URL: "https://example.com/"}},
			Facts: []GenerationFact{{
				ID: generationResultTestID(13), Kind: "current_state", ContentMarkdown: "Current state", Sources: []GenerationFactSource{{ID: generationResultTestID(14), SourceID: generationResultTestID(12)}},
			}},
		}},
	}
	return snapshot, result, started
}

func TestGenerationResultMatchesClaimSnapshot(t *testing.T) {
	snapshot, result, started := generationResultFixture(t)
	if err := result.ValidateForClaim(snapshot, started, started.Add(time.Second)); err != nil {
		t.Fatalf("valid result rejected: %v", err)
	}
}

func TestGenerationResultRejectsBrokenRelationshipsAndTimes(t *testing.T) {
	snapshot, result, started := generationResultFixture(t)
	cases := []func(*GenerationResult){
		func(r *GenerationResult) { r.Targets[0].TargetID = generationResultTestID(99) },
		func(r *GenerationResult) { r.Targets[0].Sources[0].SourceID = generationResultTestID(98) },
		func(r *GenerationResult) { r.Targets[0].Facts[0].Sources[0].SourceID = generationResultTestID(97) },
		func(r *GenerationResult) { r.Targets[0].Facts[0].Sources[0].ID = "bad" },
		func(r *GenerationResult) { r.Targets[0].Facts = nil },
		func(r *GenerationResult) { r.Targets[0].Status = "unknown" },
		func(r *GenerationResult) { r.UpdatesStartedAt = started.Add(time.Second) },
	}
	for i, mutate := range cases {
		bad := result
		bad.Targets = append([]GenerationTargetResult(nil), result.Targets...)
		bad.Targets[0].Sources = append([]GenerationSource(nil), result.Targets[0].Sources...)
		bad.Targets[0].Facts = append([]GenerationFact(nil), result.Targets[0].Facts...)
		bad.Targets[0].Facts[0].Sources = append([]GenerationFactSource(nil), result.Targets[0].Facts[0].Sources...)
		mutate(&bad)
		if err := bad.ValidateForClaim(snapshot, started, started.Add(time.Second)); err != ErrGenerationResult {
			t.Fatalf("case %d was accepted: %v", i, err)
		}
	}
	if err := result.ValidateForClaim(snapshot, started, started.Add(-time.Second)); err != ErrGenerationResult {
		t.Fatal("finished before start accepted")
	}
}

func TestGenerationResultAcceptsUnavailableTargetOnlyWithFailures(t *testing.T) {
	snapshot, result, started := generationResultFixture(t)
	target := result.Targets[0]
	target.Status = "調査できませんでした"
	target.Facts = nil
	target.AISummaryMarkdown = ""
	target.Sources = nil
	target.SourceFailures = []GenerationSourceFailure{{
		ID: generationResultTestID(15), SourceID: generationResultTestID(3), Kind: "registered",
		Name: "registered source", URL: "https://example.com/", Reason: "private technical reason",
	}}
	result.Targets[0] = target
	if err := result.ValidateForClaim(snapshot, started, started.Add(time.Second)); err != nil {
		t.Fatalf("valid unavailable target rejected: %v", err)
	}
	target.SourceFailures = nil
	result.Targets[0] = target
	if err := result.ValidateForClaim(snapshot, started, started.Add(time.Second)); err != ErrGenerationResult {
		t.Fatal("unavailable target without source failure accepted")
	}
}
