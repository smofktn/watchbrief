package domain

import "errors"

var ErrGenerationFailure = errors.New("generation failure persistence failed")

// ValidWorkerFailure accepts only already classified pre-persistence Worker failures.
// It does not decide provider behavior, timeout, or worker interruption.
func ValidWorkerFailure(kind string) bool {
	switch kind {
	case "ai_error", "invalid_output", "unexpected_error":
		return true
	}
	return false
}
