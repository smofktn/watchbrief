package domain

import (
	"encoding/json"
	"errors"
	"time"
)

var ErrGenerationQueue = errors.New("generation queue unavailable")
var ErrGenerationClaimFinished = errors.New("generation claim already finished")

// GenerationClaim is private worker input, never an API response or log value.
// Recovered represents the same start, not permission for a second execution.
type GenerationClaim struct {
	JobID          string
	AttemptID      string
	UserID         string
	CollectionID   string
	CollectionName string
	InputSnapshot  json.RawMessage
	ScheduledAt    time.Time
	QueuedAt       time.Time
	StartedAt      time.Time
	Recovered      bool
}
