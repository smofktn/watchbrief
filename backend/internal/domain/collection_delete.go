package domain

import "errors"

var (
	ErrCollectionDeleteConflict        = errors.New("collection deletion version conflict")
	ErrCollectionDeleteRequestConflict = errors.New("collection deletion request conflict")
	ErrCollectionHasActiveJobs         = errors.New("collection has active jobs")
)

type CollectionDeletion struct {
	Version string `json:"version"`
}
