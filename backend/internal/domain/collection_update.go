package domain

import (
	"errors"
	"fmt"
	"strconv"
)

var ErrUpdateConflict = errors.New("collection has changed")
var ErrUpdateRequestConflict = errors.New("update request conflicts")
var ErrCollectionNotStopped = errors.New("collection must be stopped")
var ErrCollectionNotReady = errors.New("collection requires an enabled target and a schedule")

type CollectionUpdate struct {
	NewCollection
	Version          string              `json:"version"`
	Targets          []TargetChange      `json:"targets,omitempty"`
	Sources          []SourceChange      `json:"sources,omitempty"`
	Schedule         *ScheduleChange     `json:"schedule,omitempty"`
	TargetOrder      *[]TargetOrderEntry `json:"target_order,omitempty"`
	DeleteSourceIDs  []string            `json:"delete_source_ids,omitempty"`
	DeleteScheduleID *string             `json:"delete_schedule_id,omitempty"`
	DeleteTargetIDs  []string            `json:"delete_target_ids,omitempty"`
	Enabled          *bool               `json:"enabled,omitempty"`
	StateOnly        bool                `json:"state_only,omitempty"`
}

// Decimal strings avoid loss of bigint precision in browser JSON.
func ValidCollectionVersion(value string) bool {
	n, err := strconv.ParseInt(value, 10, 64)
	return err == nil && n > 0 && strconv.FormatInt(n, 10) == value
}

func (input CollectionUpdate) Validate() error {
	if !ValidCollectionVersion(input.Version) {
		return ErrInvalidIdentifier
	}
	if input.StateOnly {
		if input.Enabled == nil || input.NewCollection != (NewCollection{}) || len(input.Targets) != 0 || len(input.Sources) != 0 || input.Schedule != nil || input.TargetOrder != nil || len(input.DeleteSourceIDs) != 0 || input.DeleteScheduleID != nil || len(input.DeleteTargetIDs) != 0 {
			return ErrInvalidIdentifier
		}
		return nil
	}
	if err := input.NewCollection.Validate(); err != nil {
		return err
	}
	if len(input.Targets)+len(input.DeleteTargetIDs) > 20 {
		return &CollectionInputError{Fields: map[string]string{"targets": "1回に保存できる対象の追加・編集・削除は20行までです。"}}
	}
	seen := map[string]bool{}
	for i, target := range input.Targets {
		if target.ClientKey != nil {
			if target.ID != nil || !ValidCreationKey(*target.ClientKey) {
				return ErrInvalidIdentifier
			}
		}
		if target.Enabled != nil && target.ID == nil {
			return ErrInvalidIdentifier
		}
		if target.ID != nil {
			if !ValidIdentifier(*target.ID) || seen[*target.ID] {
				return ErrInvalidIdentifier
			}
			seen[*target.ID] = true
		}
		// Share the established Unicode/whitespace/length rules with Collection fields.
		text := NewCollection{Name: target.Name, ResearchInstruction: target.Instruction, InitialLookbackMode: "ai"}
		if err := text.Validate(); err != nil {
			return &CollectionInputError{Fields: map[string]string{fmt.Sprintf("targets.%d", i): "対象名は1〜200文字、補足指示は10,000文字以内で入力してください。"}}
		}
	}
	deletedTargets := map[string]bool{}
	for _, id := range input.DeleteTargetIDs {
		if !ValidIdentifier(id) || deletedTargets[id] || seen[id] {
			return ErrInvalidIdentifier
		}
		deletedTargets[id] = true
	}
	if input.TargetOrder == nil {
		for _, target := range input.Targets {
			if target.ClientKey != nil {
				return ErrInvalidIdentifier
			}
		}
	} else {
		newKeys := map[string]bool{}
		for _, target := range input.Targets {
			if target.ID == nil {
				if target.ClientKey == nil || newKeys[*target.ClientKey] {
					return ErrInvalidIdentifier
				}
				newKeys[*target.ClientKey] = true
			}
		}
		orderIDs, orderKeys := map[string]bool{}, map[string]bool{}
		for _, item := range *input.TargetOrder {
			if (item.ID == nil) == (item.ClientKey == nil) {
				return ErrInvalidIdentifier
			}
			if item.ID != nil {
				if !ValidIdentifier(*item.ID) || orderIDs[*item.ID] || deletedTargets[*item.ID] {
					return ErrInvalidIdentifier
				}
				orderIDs[*item.ID] = true
			} else {
				if !ValidCreationKey(*item.ClientKey) || orderKeys[*item.ClientKey] || !newKeys[*item.ClientKey] {
					return ErrInvalidIdentifier
				}
				orderKeys[*item.ClientKey] = true
			}
		}
		if len(orderKeys) != len(newKeys) {
			return ErrInvalidIdentifier
		}
	}
	if len(input.Sources)+len(input.DeleteSourceIDs) > 20 {
		return &CollectionInputError{Fields: map[string]string{"sources": "1回に保存できる情報源の追加・編集・削除は20行までです。"}}
	}
	sourceIDs := map[string]bool{}
	for _, source := range input.Sources {
		if !ValidIdentifier(source.WatchTargetID) || deletedTargets[source.WatchTargetID] {
			return ErrInvalidIdentifier
		}
		if source.ID != nil {
			if !ValidIdentifier(*source.ID) || sourceIDs[*source.ID] {
				return ErrInvalidIdentifier
			}
			sourceIDs[*source.ID] = true
		}
		text := NewCollection{Name: source.Name, ResearchInstruction: source.Instruction, InitialLookbackMode: "ai"}
		if text.Validate() != nil || !ValidSourceURL(source.URL) {
			return &CollectionInputError{Fields: map[string]string{"sources": "情報源の表示名・URL・補足指示を確認してください。"}}
		}
	}
	for _, sourceID := range input.DeleteSourceIDs {
		if !ValidIdentifier(sourceID) || sourceIDs[sourceID] {
			return ErrInvalidIdentifier
		}
		sourceIDs[sourceID] = true
	}
	if input.DeleteScheduleID != nil && (!ValidIdentifier(*input.DeleteScheduleID) || input.Schedule != nil) {
		return ErrInvalidIdentifier
	}
	if input.Schedule != nil {
		if input.Schedule.ID != nil && !ValidIdentifier(*input.Schedule.ID) {
			return ErrInvalidIdentifier
		}
		if !ValidCron(input.Schedule.CronExpression) {
			return &CollectionInputError{Fields: map[string]string{"schedule": "日本時間の5フィールドcron式を入力してください。"}}
		}
	}
	return nil
}

type CollectionUpdateResult struct {
	ID      string `json:"id"`
	Version string `json:"version"`
}

// TargetChange is an explicit edit, never a replacement/deletion of omitted rows.
type TargetChange struct {
	ID          *string `json:"id"`
	Name        string  `json:"name"`
	Instruction string  `json:"instruction"`
	ClientKey   *string `json:"client_key,omitempty"`
	Enabled     *bool   `json:"enabled,omitempty"`
}

type TargetOrderEntry struct {
	ID        *string `json:"id,omitempty"`
	ClientKey *string `json:"client_key,omitempty"`
}
