package usecase

import (
	"context"
	"crypto/sha256"
	"encoding/json"

	"github.com/smofktn/watchbrief/backend/internal/domain"
)

type CollectionDeleteStore interface {
	UserIDBySessionHash(context.Context, [32]byte) (string, error)
	DeleteOwnedCollection(context.Context, string, string, string, [32]byte, domain.CollectionDeletion) error
}
type DeleteCollection struct{ Store CollectionDeleteStore }

func (uc DeleteCollection) Delete(ctx context.Context, digest [32]byte, id, key string, input domain.CollectionDeletion) error {
	if ctx.Err() != nil || uc.Store == nil {
		return domain.ErrCollectionStore
	}
	owner, err := uc.Store.UserIDBySessionHash(ctx, digest)
	if err != nil {
		return err
	}
	if !domain.ValidIdentifier(id) || !domain.ValidCreationKey(key) || !domain.ValidCollectionVersion(input.Version) {
		return domain.ErrInvalidIdentifier
	}
	body, err := json.Marshal(struct {
		ID string `json:"id"`
		domain.CollectionDeletion
	}{id, input})
	if err != nil {
		return domain.ErrCollectionStore
	}
	return uc.Store.DeleteOwnedCollection(ctx, owner, id, key, sha256.Sum256(body), input)
}
