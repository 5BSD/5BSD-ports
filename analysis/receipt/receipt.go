// Package receipt is a non-integrated storage primitive for a future CNI
// recovery protocol. It does not claim ownership of kernel objects or IPAM.
// Its directory must be privately owned and inaccessible to other writers.
package receipt

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"syscall"
)

var ErrBusy = errors.New("receipt owner is busy")
var ErrConflict = errors.New("receipt generation or state conflict")

type Record struct {
	Version    int    `json:"version"`
	Owner      string `json:"owner"`
	Generation uint64 `json:"generation"`
	Phase      string `json:"phase"`
}
type Store struct {
	dir  string
	key  string
	lock *os.File
}

// Open acquires a nonblocking per-owner lock. The lock file is permanent and
// is never unlinked. Close releases by close, not LOCK_UN: the running host's
// known flock LOCK_UN bug affects shared open files. Callers must not duplicate
// the lock descriptor, pass it to children, or use the store concurrently.
func Open(dir, owner string) (*Store, error) {
	if owner == "" || len(owner) > 4096 {
		return nil, errors.New("invalid owner")
	}
	st, err := os.Lstat(dir)
	if err != nil {
		return nil, err
	}
	if !st.IsDir() || st.Mode()&os.ModeSymlink != 0 || st.Mode().Perm() != 0700 {
		return nil, errors.New("unsafe receipt directory")
	}
	raw, ok := st.Sys().(*syscall.Stat_t)
	if !ok || raw.Uid != uint32(os.Geteuid()) {
		return nil, errors.New("receipt directory not owned by caller")
	}
	sum := sha256.Sum256([]byte(owner))
	key := hex.EncodeToString(sum[:])
	path := filepath.Join(dir, key+".lock")
	fd, err := syscall.Open(path, syscall.O_CREAT|syscall.O_RDWR|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0600)
	if err != nil {
		return nil, err
	}
	lock := os.NewFile(uintptr(fd), path)
	info, err := lock.Stat()
	if err != nil {
		lock.Close()
		return nil, err
	}
	lstat, err := os.Lstat(path)
	if err != nil || !os.SameFile(info, lstat) || !info.Mode().IsRegular() || info.Mode().Perm() != 0600 {
		lock.Close()
		return nil, errors.New("unsafe lock file")
	}
	if err = syscall.Flock(fd, syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
		lock.Close()
		if errors.Is(err, syscall.EWOULDBLOCK) {
			return nil, ErrBusy
		}
		return nil, err
	}
	lstat, err = os.Lstat(path)
	if err != nil || !os.SameFile(info, lstat) {
		lock.Close()
		return nil, errors.New("lock replaced")
	}
	raw, ok = info.Sys().(*syscall.Stat_t)
	if !ok || raw.Uid != uint32(os.Geteuid()) || raw.Nlink != 1 {
		lock.Close()
		return nil, errors.New("unsafe lock ownership")
	}
	return &Store{dir: dir, key: key, lock: lock}, nil
}
func (s *Store) Close() error {
	if s.lock == nil {
		return errors.New("closed")
	}
	e := s.lock.Close()
	s.lock = nil
	return e
}
func (s *Store) Read() (Record, error) {
	var r Record
	if s.lock == nil {
		return r, errors.New("closed")
	}
	path := filepath.Join(s.dir, s.key+".json")
	fd, err := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0)
	if err != nil {
		return r, err
	}
	f := os.NewFile(uintptr(fd), path)
	defer f.Close()
	st, err := f.Stat()
	if err != nil {
		return r, err
	}
	if !st.Mode().IsRegular() || st.Mode().Perm() != 0600 || st.Size() > 16384 {
		return r, errors.New("unsafe receipt file")
	}
	data, err := io.ReadAll(f)
	if err != nil {
		return r, err
	}
	if err = json.Unmarshal(data, &r); err != nil {
		return r, err
	}
	if r.Version != 1 || r.Owner == "" || r.Generation == 0 || (r.Phase != "active" && r.Phase != "deleting" && r.Phase != "retired") {
		return r, errors.New("invalid receipt")
	}
	sum := sha256.Sum256([]byte(r.Owner))
	if hex.EncodeToString(sum[:]) != s.key {
		return r, errors.New("owner mismatch")
	}
	return r, nil
}

// Write replaces the record durably before returning. Errors after rename are
// ambiguous and callers must inspect under the lock; they must not retry a
// side effect on the assumption that a failing Write left no record.
func (s *Store) Write(r Record) error {
	if s.lock == nil {
		return errors.New("closed")
	}
	sum := sha256.Sum256([]byte(r.Owner))
	if r.Version != 1 || r.Generation == 0 || hex.EncodeToString(sum[:]) != s.key || (r.Phase != "active" && r.Phase != "deleting" && r.Phase != "retired") {
		return errors.New("invalid receipt")
	}
	prior, err := s.Read()
	if err != nil && !errors.Is(err, os.ErrNotExist) {
		return err
	}
	if err == nil {
		if r.Generation != prior.Generation && !(prior.Phase == "retired" && prior.Generation != ^uint64(0) && r.Generation == prior.Generation+1 && r.Phase == "active") {
			return ErrConflict
		}
		if r.Generation == prior.Generation && !(r.Phase == prior.Phase || prior.Phase == "active" && r.Phase == "deleting" || prior.Phase == "deleting" && r.Phase == "retired") {
			return ErrConflict
		}
	} else if r.Generation != 1 || r.Phase != "active" {
		return ErrConflict
	}
	data, err := json.Marshal(r)
	if err != nil {
		return err
	}
	data = append(data, '\n')
	var suffix [16]byte
	if _, err = rand.Read(suffix[:]); err != nil {
		return err
	}
	tmp := filepath.Join(s.dir, "."+s.key+"."+hex.EncodeToString(suffix[:]))
	fd, err := syscall.Open(tmp, syscall.O_WRONLY|syscall.O_CREAT|syscall.O_EXCL|syscall.O_NOFOLLOW|syscall.O_CLOEXEC, 0600)
	if err != nil {
		return err
	}
	f := os.NewFile(uintptr(fd), tmp)
	defer os.Remove(tmp)
	if n, e := f.Write(data); e != nil || n != len(data) {
		f.Close()
		if e != nil {
			return e
		}
		return io.ErrShortWrite
	}
	if err = f.Sync(); err != nil {
		f.Close()
		return err
	}
	if err = f.Close(); err != nil {
		return err
	}
	if err = os.Rename(tmp, filepath.Join(s.dir, s.key+".json")); err != nil {
		return err
	}
	d, err := os.Open(s.dir)
	if err != nil {
		return fmt.Errorf("receipt replaced; directory open: %w", err)
	}
	defer d.Close()
	if err = d.Sync(); err != nil {
		return fmt.Errorf("receipt replaced; directory sync: %w", err)
	}
	return nil
}
