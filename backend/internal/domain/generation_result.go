package domain

import (
	"encoding/json"
	"errors"
	"time"
)

var ErrGenerationResult = errors.New("invalid generation result")
var ErrGenerationCompletion = errors.New("generation completion failed")
var ErrGenerationCompletionFinished = errors.New("generation attempt already finished")

// GenerationResult is a validated Report aggregate. Its fields contain private data.
type GenerationResult struct {
	ReportID         string
	BodyMarkdown     string
	SummaryMarkdown  string
	UpdatesStartedAt time.Time
	Targets          []GenerationTargetResult
}

type GenerationTargetResult struct {
	ID                string
	TargetID          string
	TargetName        string
	DisplayOrder      int32
	Status            string
	AISummaryMarkdown string
	Facts             []GenerationFact
	Sources           []GenerationSource
	SourceFailures    []GenerationSourceFailure
}

type GenerationFact struct {
	ID              string
	Kind            string
	ContentMarkdown string
	DisplayOrder    int32
	Sources         []GenerationFactSource
}

type GenerationFactSource struct {
	ID       string
	SourceID string
}

type GenerationSource struct {
	ID       string
	SourceID string // Empty for a discovered source.
	Kind     string
	Name     string
	URL      string
}

type GenerationSourceFailure struct {
	ID       string
	SourceID string // Empty for a discovered source.
	Kind     string
	Name     string
	URL      string
	Reason   string
}

// ValidateForClaim checks the persistence relationships against the immutable Job snapshot.
// Markdown generation and provider-response validation are performed by a later Worker layer.
func (r GenerationResult) ValidateForClaim(snapshot json.RawMessage, startedAt, finishedAt time.Time) error {
	var input generationSnapshot
	if json.Unmarshal(snapshot, &input) != nil || input.SchemaVersion != 1 || len(input.Targets) == 0 ||
		!ValidIdentifier(r.ReportID) || r.BodyMarkdown == "" || startedAt.IsZero() || finishedAt.IsZero() ||
		finishedAt.Before(startedAt) || r.UpdatesStartedAt.IsZero() || r.UpdatesStartedAt.After(startedAt) ||
		len(r.Targets) != len(input.Targets) {
		return ErrGenerationResult
	}
	targetIDs, sourceIDs, factIDs, linkIDs, failureIDs := map[string]bool{}, map[string]bool{}, map[string]bool{}, map[string]bool{}, map[string]bool{}
	for i, target := range r.Targets {
		want := input.Targets[i]
		if !ValidIdentifier(target.ID) || !ValidIdentifier(target.TargetID) || target.TargetID != want.ID ||
			targetIDs[target.ID] || target.TargetName != want.Name || target.DisplayOrder != want.DisplayOrder ||
			!validReportStatus(target.Status) {
			return ErrGenerationResult
		}
		targetIDs[target.ID] = true
		registered := make(map[string]generationSnapshotSource, len(want.Sources))
		for _, source := range want.Sources {
			registered[source.ID] = source
		}
		targetSources, representedRegistered := map[string]bool{}, map[string]bool{}
		for _, source := range target.Sources {
			if !ValidIdentifier(source.ID) || sourceIDs[source.ID] || targetSources[source.ID] || source.Name == "" || !ValidSourceURL(source.URL) {
				return ErrGenerationResult
			}
			sourceIDs[source.ID], targetSources[source.ID] = true, true
			if source.Kind == "registered" {
				saved, ok := registered[source.SourceID]
				if !ok || source.SourceID == "" || representedRegistered[source.SourceID] || source.Name != saved.Name || source.URL != saved.URL {
					return ErrGenerationResult
				}
				representedRegistered[source.SourceID] = true
			} else if source.Kind != "discovered" || source.SourceID != "" {
				return ErrGenerationResult
			}
		}
		failedSources := map[string]bool{}
		for _, failure := range target.SourceFailures {
			if !ValidIdentifier(failure.ID) || failureIDs[failure.ID] || failure.Name == "" || failure.Reason == "" || !ValidSourceURL(failure.URL) {
				return ErrGenerationResult
			}
			failureIDs[failure.ID] = true
			if failure.Kind == "registered" {
				saved, ok := registered[failure.SourceID]
				if !ok || failure.SourceID == "" || representedRegistered[failure.SourceID] || failure.Name != saved.Name || failure.URL != saved.URL {
					return ErrGenerationResult
				}
				representedRegistered[failure.SourceID] = true
			} else if failure.Kind != "discovered" || failure.SourceID != "" {
				return ErrGenerationResult
			}
			if failure.SourceID != "" && failedSources[failure.SourceID] {
				return ErrGenerationResult
			}
			if failure.SourceID != "" {
				failedSources[failure.SourceID] = true
			}
		}
		for sourceID := range registered {
			if !representedRegistered[sourceID] {
				return ErrGenerationResult
			}
		}
		currentState := false
		for _, fact := range target.Facts {
			if !ValidIdentifier(fact.ID) || factIDs[fact.ID] || fact.ContentMarkdown == "" ||
				(fact.Kind != "current_state" && fact.Kind != "update") || len(fact.Sources) == 0 {
				return ErrGenerationResult
			}
			factIDs[fact.ID] = true
			currentState = currentState || fact.Kind == "current_state"
			links := map[string]bool{}
			for _, link := range fact.Sources {
				if !ValidIdentifier(link.ID) || linkIDs[link.ID] || links[link.SourceID] || !targetSources[link.SourceID] {
					return ErrGenerationResult
				}
				linkIDs[link.ID] = true
				links[link.SourceID] = true
			}
		}
		if target.Status == "調査できませんでした" {
			if len(target.Facts) != 0 || len(target.SourceFailures) == 0 || target.AISummaryMarkdown != "" {
				return ErrGenerationResult
			}
		} else if !currentState {
			return ErrGenerationResult
		}
	}
	return nil
}

func validReportStatus(value string) bool {
	return value == "重要な変化あり" || value == "重要な変化なし" || value == "調査できませんでした"
}
