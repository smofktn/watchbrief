package domain

import (
	"encoding/json"
	"errors"
	"sort"
)

var ErrGenerationSnapshot = errors.New("invalid generation snapshot input")

// These allowlisted fields are private generation input, never log values.
// Do not marshal Collection directly: it contains unrelated current settings.
type generationSnapshot struct {
	SchemaVersion       int                        `json:"schema_version"`
	ResearchInstruction string                     `json:"research_instruction"`
	InitialLookbackMode string                     `json:"initial_lookback_mode"`
	InitialLookbackDays *int32                     `json:"initial_lookback_days"`
	Targets             []generationSnapshotTarget `json:"targets"`
}

type generationSnapshotTarget struct {
	ID           string                     `json:"id"`
	Name         string                     `json:"name"`
	Instruction  string                     `json:"instruction"`
	DisplayOrder int32                      `json:"display_order"`
	Sources      []generationSnapshotSource `json:"sources"`
}

type generationSnapshotSource struct {
	ID          string `json:"id"`
	Name        string `json:"name"`
	URL         string `json:"url"`
	Instruction string `json:"instruction"`
}

// BuildGenerationSnapshot freezes enabled targets into independent JSON bytes.
// The caller must read coherent settings and save the Job in one transaction.
// Eligibility, ownership, schedules and persistence are not checked here.
// The caller must not mutate input concurrently with this function.
func BuildGenerationSnapshot(input Collection) (json.RawMessage, error) {
	// Reuse existing field rules without including Collection's name in input.
	settings := NewCollection{
		Name: "snapshot", ResearchInstruction: input.ResearchInstruction,
		InitialLookbackMode: input.InitialLookbackMode, InitialLookbackDays: input.InitialLookbackDays,
	}
	if settings.Validate() != nil {
		return nil, ErrGenerationSnapshot
	}
	snapshot := generationSnapshot{
		SchemaVersion: 1, ResearchInstruction: input.ResearchInstruction,
		InitialLookbackMode: input.InitialLookbackMode, InitialLookbackDays: input.InitialLookbackDays,
		Targets: make([]generationSnapshotTarget, 0),
	}
	targetIDs, sourceIDs := map[string]bool{}, map[string]bool{}
	for _, target := range input.Targets {
		if !target.Enabled {
			continue
		}
		text := NewCollection{Name: target.Name, ResearchInstruction: target.Instruction, InitialLookbackMode: "ai"}
		if !ValidIdentifier(target.ID) || targetIDs[target.ID] || text.Validate() != nil {
			return nil, ErrGenerationSnapshot
		}
		targetIDs[target.ID] = true
		copyTarget := generationSnapshotTarget{
			ID: target.ID, Name: target.Name, Instruction: target.Instruction, DisplayOrder: target.DisplayOrder,
			Sources: make([]generationSnapshotSource, 0, len(target.Sources)),
		}
		for _, source := range target.Sources {
			text := NewCollection{Name: source.Name, ResearchInstruction: source.Instruction, InitialLookbackMode: "ai"}
			if !ValidIdentifier(source.ID) || sourceIDs[source.ID] || text.Validate() != nil || !ValidSourceURL(source.URL) {
				return nil, ErrGenerationSnapshot
			}
			sourceIDs[source.ID] = true
			copyTarget.Sources = append(copyTarget.Sources, generationSnapshotSource{
				ID: source.ID, Name: source.Name, URL: source.URL, Instruction: source.Instruction,
			})
		}
		sort.Slice(copyTarget.Sources, func(i, j int) bool { return copyTarget.Sources[i].ID < copyTarget.Sources[j].ID })
		snapshot.Targets = append(snapshot.Targets, copyTarget)
	}
	if len(snapshot.Targets) == 0 {
		return nil, ErrGenerationSnapshot
	}
	sort.Slice(snapshot.Targets, func(i, j int) bool {
		a, b := snapshot.Targets[i], snapshot.Targets[j]
		if a.DisplayOrder == b.DisplayOrder {
			return a.ID < b.ID
		}
		return a.DisplayOrder < b.DisplayOrder
	})
	body, err := json.Marshal(snapshot)
	if err != nil {
		return nil, ErrGenerationSnapshot
	}
	return body, nil
}
