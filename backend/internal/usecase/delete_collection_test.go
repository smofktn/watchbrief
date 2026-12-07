package usecase

import (
	"context"
	"errors"
	"github.com/smofktn/watchbrief/backend/internal/domain"
	"testing"
)

type deleteStoreStub struct {
	auth   error
	calls  int
	owner  string
	digest [32]byte
}

func (s *deleteStoreStub) UserIDBySessionHash(context.Context, [32]byte) (string, error) {
	return "session-owner", s.auth
}
func (s *deleteStoreStub) DeleteOwnedCollection(_ context.Context, owner, id, key string, digest [32]byte, input domain.CollectionDeletion) error {
	s.calls++
	s.owner = owner
	s.digest = digest
	return nil
}
func TestDeleteAuthenticatesAndBindsVersionAndTarget(t *testing.T) {
	const id = "01ARZ3NDEKTSV4RRFFQ69G5FAV"
	const key = "00112233-4455-4677-8899-aabbccddeeff"
	s := &deleteStoreStub{auth: domain.ErrUnauthenticated}
	uc := DeleteCollection{Store: s}
	input := domain.CollectionDeletion{Version: "1"}
	if err := uc.Delete(context.Background(), [32]byte{}, "bad", key, input); !errors.Is(err, domain.ErrUnauthenticated) {
		t.Fatal("authenticate first")
	}
	s.auth = nil
	for _, v := range []string{"", "0", "01", "+1", "1.0", "9223372036854775808"} {
		if err := uc.Delete(context.Background(), [32]byte{}, id, key, domain.CollectionDeletion{Version: v}); err == nil {
			t.Fatal("invalid version")
		}
	}
	if err := uc.Delete(context.Background(), [32]byte{}, id, "bad", input); err == nil {
		t.Fatal("invalid key")
	}
	if s.calls != 0 {
		t.Fatal("invalid input saved")
	}
	if err := uc.Delete(context.Background(), [32]byte{}, id, key, input); err != nil || s.owner != "session-owner" {
		t.Fatal("owner")
	}
	previous := s.digest
	input.Version = "2"
	uc.Delete(context.Background(), [32]byte{}, id, key, input)
	if s.digest == previous {
		t.Fatal("version not bound")
	}
	previous = s.digest
	uc.Delete(context.Background(), [32]byte{}, "01ARZ3NDEKTSV4RRFFQ69G5FAW", key, input)
	if s.digest == previous {
		t.Fatal("target not bound")
	}
}
