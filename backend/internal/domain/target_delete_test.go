package domain

import "testing"

func TestTargetDeletionValidation(t *testing.T) {
	id := "01ARZ3NDEKTSV4RRFFQ69G5FAV"
	input := CollectionUpdate{NewCollection: NewCollection{Name: "架空", InitialLookbackMode: "ai"}, Version: "1", DeleteTargetIDs: []string{id}}
	if err := input.Validate(); err != nil {
		t.Fatal(err)
	}
	invalid := []CollectionUpdate{}
	bad := input
	bad.DeleteTargetIDs = []string{id, id}
	invalid = append(invalid, bad)
	bad = input
	bad.DeleteTargetIDs = []string{"bad"}
	invalid = append(invalid, bad)
	bad = input
	bad.Targets = []TargetChange{{ID: &id, Name: "架空"}}
	invalid = append(invalid, bad)
	bad = input
	bad.Sources = []SourceChange{{WatchTargetID: id, Name: "架空", URL: "https://example.com"}}
	invalid = append(invalid, bad)
	bad = input
	order := []TargetOrderEntry{{ID: &id}}
	bad.TargetOrder = &order
	invalid = append(invalid, bad)
	for _, candidate := range invalid {
		if candidate.Validate() == nil {
			t.Fatal("accepted contradictory or invalid target deletion")
		}
	}
	input.Targets = make([]TargetChange, 19)
	for i := range input.Targets {
		input.Targets[i] = TargetChange{Name: "架空"}
	}
	if err := input.Validate(); err != nil {
		t.Fatal("20 combined changes rejected", err)
	}
	input.Targets = append(input.Targets, TargetChange{Name: "架空"})
	if input.Validate() == nil {
		t.Fatal("21 combined changes accepted")
	}
}
