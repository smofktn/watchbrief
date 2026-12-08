package domain_test

import (
	"bytes"
	"encoding/json"
	"fmt"
	"reflect"
	"strings"
	"sync"
	"testing"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

func snapshotID(n int) string { return fmt.Sprintf("%026d", n) }

func snapshotFixture() domain.Collection {
	days := int32(7)
	return domain.Collection{
		CollectionSummary: domain.CollectionSummary{ID: snapshotID(1), Name: "private collection name", Enabled: false, DisplayOrder: 99},
		Version:           "999", ResearchInstruction: "調査方針\n そのまま保持 ", InitialLookbackMode: "days", InitialLookbackDays: &days,
		Schedule: &domain.CollectionSchedule{ID: snapshotID(2), CronExpression: "private schedule marker"},
		Targets: []domain.WatchTarget{
			{ID: snapshotID(5), Name: "後ろ", Enabled: true, DisplayOrder: 8, Sources: []domain.InformationSource{
				{ID: snapshotID(12), Name: "出典12", URL: "https://example.com/?a=1&b=2", Instruction: "source instruction"},
				{ID: snapshotID(11), Name: "出典11", URL: "https://example.com/?a=1&b=2"},
			}},
			{ID: snapshotID(4), Name: "同順位後ろ", Instruction: "補足", Enabled: true, DisplayOrder: -4},
			{ID: snapshotID(3), Name: " 先頭😀 ", Enabled: true, DisplayOrder: -4},
			{ID: "disabled-private-marker", Name: "", Enabled: false, Sources: []domain.InformationSource{{URL: "disabled-private-marker"}}},
		},
	}
}

func buildSnapshot(t *testing.T, c domain.Collection) json.RawMessage {
	t.Helper()
	b, err := domain.BuildGenerationSnapshot(c)
	if err != nil || !json.Valid(b) {
		t.Fatalf("build failed: %v", err)
	}
	return b
}

// Check the wire contract independently, rather than decoding into production structs.
func TestGenerationSnapshotHappyPath(t *testing.T) {
	c := snapshotFixture()
	before, _ := json.Marshal(c)
	body := buildSnapshot(t, c)
	want := `{"schema_version":1,"research_instruction":"調査方針\n そのまま保持 ","initial_lookback_mode":"days","initial_lookback_days":7,"targets":[{"id":"00000000000000000000000003","name":" 先頭😀 ","instruction":"","display_order":-4,"sources":[]},{"id":"00000000000000000000000004","name":"同順位後ろ","instruction":"補足","display_order":-4,"sources":[]},{"id":"00000000000000000000000005","name":"後ろ","instruction":"","display_order":8,"sources":[{"id":"00000000000000000000000011","name":"出典11","url":"https://example.com/?a=1&b=2","instruction":""},{"id":"00000000000000000000000012","name":"出典12","url":"https://example.com/?a=1&b=2","instruction":"source instruction"}]}]}`
	var gotJSON, wantJSON any
	if json.Unmarshal(body, &gotJSON) != nil || json.Unmarshal([]byte(want), &wantJSON) != nil || !reflect.DeepEqual(gotJSON, wantJSON) {
		t.Fatal("snapshot does not match the allowlisted JSON contract")
	}
	after, _ := json.Marshal(c)
	if !bytes.Equal(before, after) {
		t.Fatal("builder changed current settings")
	}
	if !bytes.Equal(body, buildSnapshot(t, c)) {
		t.Fatal("same input is not reproducible")
	}
	// Collection state, cron and name do not participate in generation input.
	c.Enabled = true
	c.Name = "changed current name"
	c.Version = "1000"
	c.Schedule = nil
	if !bytes.Equal(body, buildSnapshot(t, c)) {
		t.Fatal("unrelated current settings leaked into the snapshot")
	}
	// Reordering reads cannot change canonical target/source ordering.
	c.Targets[0], c.Targets[2] = c.Targets[2], c.Targets[0]
	c.Targets[2].Sources[0], c.Targets[2].Sources[1] = c.Targets[2].Sources[1], c.Targets[2].Sources[0]
	if !bytes.Equal(body, buildSnapshot(t, c)) {
		t.Fatal("equivalent read order changed the snapshot")
	}
	c.Targets[0].Sources = []domain.InformationSource{}
	if !bytes.Equal(body, buildSnapshot(t, c)) {
		t.Fatal("nil and empty source lists differ")
	}
}

func TestGenerationSnapshotIsIndependent(t *testing.T) {
	c := snapshotFixture()
	first := buildSnapshot(t, c)
	saved := bytes.Clone(first)
	*c.InitialLookbackDays = 365
	c.ResearchInstruction = "new research"
	c.Targets[0].Name = "new target"
	c.Targets[0].Instruction = "new instruction"
	c.Targets[0].DisplayOrder = 0
	c.Targets[0].Sources[0].URL = "https://example.org/"
	c.Targets[0].Sources[0].Name = "new source"
	c.Targets[0].Sources[0].Instruction = "new source instruction"
	c.Targets = nil
	if !bytes.Equal(first, saved) {
		t.Fatal("current edits changed already built JSON")
	}
	second := buildSnapshot(t, snapshotFixture())
	first[0] = ' '
	if !bytes.Equal(second, saved) {
		t.Fatal("separate calls share output memory")
	}
}

func TestGenerationSnapshotRejectsInvalidInput(t *testing.T) {
	cases := []struct {
		name   string
		mutate func(*domain.Collection)
	}{
		{"no targets", func(c *domain.Collection) { c.Targets = nil }},
		{"all disabled", func(c *domain.Collection) {
			for i := range c.Targets {
				c.Targets[i].Enabled = false
			}
		}},
		{"unknown mode", func(c *domain.Collection) { c.InitialLookbackMode = "unknown" }},
		{"ai with days", func(c *domain.Collection) { c.InitialLookbackMode = "ai" }},
		{"days missing", func(c *domain.Collection) { c.InitialLookbackDays = nil }},
		{"days zero", func(c *domain.Collection) { *c.InitialLookbackDays = 0 }},
		{"days negative", func(c *domain.Collection) { *c.InitialLookbackDays = -1 }},
		{"days 366", func(c *domain.Collection) { *c.InitialLookbackDays = 366 }},
		{"research too long", func(c *domain.Collection) { c.ResearchInstruction = strings.Repeat("界", 10001) }},
		{"invalid unicode", func(c *domain.Collection) { c.ResearchInstruction = string([]byte{255}) }},
		{"nul text", func(c *domain.Collection) { c.ResearchInstruction = "private\x00marker" }},
		{"invalid target id", func(c *domain.Collection) { c.Targets[0].ID = "private invalid id" }},
		{"duplicate target id", func(c *domain.Collection) { c.Targets[1].ID = c.Targets[0].ID }},
		{"empty target name", func(c *domain.Collection) { c.Targets[0].Name = " \n" }},
		{"long target name", func(c *domain.Collection) { c.Targets[0].Name = strings.Repeat("界", 201) }},
		{"target instruction", func(c *domain.Collection) { c.Targets[0].Instruction = strings.Repeat("界", 10001) }},
		{"source id", func(c *domain.Collection) { c.Targets[0].Sources[0].ID = "invalid" }},
		{"duplicate source id", func(c *domain.Collection) { c.Targets[0].Sources[0].ID = c.Targets[0].Sources[1].ID }},
		{"source across targets", func(c *domain.Collection) { c.Targets[1].Sources = c.Targets[0].Sources[:1] }},
		{"source name", func(c *domain.Collection) { c.Targets[0].Sources[0].Name = "" }},
		{"long source name", func(c *domain.Collection) { c.Targets[0].Sources[0].Name = strings.Repeat("界", 201) }},
		{"source instruction", func(c *domain.Collection) { c.Targets[0].Sources[0].Instruction = strings.Repeat("界", 10001) }},
		{"source url", func(c *domain.Collection) { c.Targets[0].Sources[0].URL = "https://user:private-marker@example.com/" }},
		{"source invalid utf8", func(c *domain.Collection) { c.Targets[0].Sources[0].Instruction = string([]byte{255}) }},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			c := snapshotFixture()
			tc.mutate(&c)
			before, _ := json.Marshal(c)
			body, err := domain.BuildGenerationSnapshot(c)
			if body != nil || err != domain.ErrGenerationSnapshot || err.Error() != "invalid generation snapshot input" {
				t.Fatal("invalid input did not return the fixed error without partial JSON")
			}
			after, _ := json.Marshal(c)
			if !bytes.Equal(before, after) {
				t.Fatal("rejection changed input")
			}
		})
	}
}

func TestGenerationSnapshotBoundariesAndNoMutationRequestLimit(t *testing.T) {
	for _, days := range []int32{1, 365} {
		c := snapshotFixture()
		c.InitialLookbackDays = &days
		c.ResearchInstruction = strings.Repeat("界", 10000)
		c.Targets[0].Name = strings.Repeat("界", 200)
		c.Targets[0].Instruction = strings.Repeat("界", 10000)
		c.Targets[0].Sources[0].Name = strings.Repeat("界", 200)
		c.Targets[0].Sources[0].Instruction = strings.Repeat("界", 10000)
		c.Targets[0].Sources[0].URL = "https://example.com/" + strings.Repeat("a", 2048-len("https://example.com/"))
		buildSnapshot(t, c)
		c.Targets[0].Sources[0].URL += "a"
		if b, e := domain.BuildGenerationSnapshot(c); b != nil || e != domain.ErrGenerationSnapshot {
			t.Fatal("long URL accepted")
		}
	}
	c := snapshotFixture()
	c.InitialLookbackMode, c.InitialLookbackDays = "ai", nil
	c.Targets = nil
	for i := range 25 {
		target := domain.WatchTarget{ID: snapshotID(i + 1), Name: "架空対象", Enabled: true}
		for j := range 25 {
			target.Sources = append(target.Sources, domain.InformationSource{ID: snapshotID(100 + i*25 + j), Name: "架空出典", URL: "https://example.com/"})
		}
		c.Targets = append(c.Targets, target)
	}
	b := buildSnapshot(t, c)
	var fields map[string]json.RawMessage
	if json.Unmarshal(b, &fields) != nil || string(fields["initial_lookback_days"]) != "null" {
		t.Fatal("AI lookback must explicitly store null days")
	}
	var parsed struct {
		Days    *int `json:"initial_lookback_days"`
		Targets []struct {
			Sources []any `json:"sources"`
		} `json:"targets"`
	}
	if json.Unmarshal(b, &parsed) != nil || parsed.Days != nil || len(parsed.Targets) != 25 || len(parsed.Targets[0].Sources) != 25 {
		t.Fatal("builder imposed mutation request limits or changed AI lookback")
	}
}

func TestGenerationSnapshotConcurrentReads(t *testing.T) {
	c := snapshotFixture()
	want := buildSnapshot(t, c)
	var wg sync.WaitGroup
	for range 8 {
		wg.Go(func() {
			for range 10 {
				got, err := domain.BuildGenerationSnapshot(c)
				if err != nil || !bytes.Equal(got, want) {
					t.Error("concurrent read changed result")
				}
			}
		})
	}
	wg.Wait()
}
