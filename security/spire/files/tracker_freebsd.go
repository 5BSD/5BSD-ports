//go:build freebsd

package peertracker

import (
	"errors"
	"fmt"
	"sync"
	"unsafe"

	"github.com/sirupsen/logrus"
	"golang.org/x/sys/unix"
)

// 5BSD source ABI at /usr/src revision 1dbf9f7c8aa8. The token remains
// opaque here. These operations must never be called for a caller-supplied
// token, or before the peer transport has been qualified.
const (
	spireSysAuditTokenCheck = 1013
	spireSysPDOpenToken     = 1014
	spirePDNonOwning        = 0x01 // PD_DAEMON: closing must not kill the workload
	spirePDCloexec          = 0x02 // PD_CLOEXEC
)

type tokenOps struct {
	open  func(*[8]uint64, int) (int, error)
	pid   func(int) (int32, error)
	check func(*[8]uint64) error
	close func(int) error
}

func nativeTokenOps() tokenOps {
	return tokenOps{
		open: func(token *[8]uint64, flags int) (int, error) {
			fd, _, errno := unix.Syscall(spireSysPDOpenToken, uintptr(unsafe.Pointer(token)), uintptr(flags), 0)
			if errno != 0 {
				return -1, errno
			}
			return int(fd), nil
		},
		pid: func(fd int) (int32, error) {
			var pid int32
			_, _, errno := unix.Syscall(unix.SYS_PDGETPID, uintptr(fd), uintptr(unsafe.Pointer(&pid)), 0)
			if errno != 0 {
				return 0, errno
			}
			return pid, nil
		},
		check: func(token *[8]uint64) error {
			_, _, errno := unix.Syscall(spireSysAuditTokenCheck, uintptr(unsafe.Pointer(token)), 0, 0)
			if errno != 0 {
				return errno
			}
			return nil
		},
		close: unix.Close,
	}
}

type tokenTracker struct {
	mu       sync.Mutex
	closed   bool
	ops      tokenOps
	watchers map[*tokenWatcher]struct{}
}

type tokenWatcher struct {
	tracker *tokenTracker
	token   [8]uint64
	pid     int32
	fd      int
	closed  bool
}

func newTracker(_ logrus.FieldLogger) (*tokenTracker, error) {
	return newTokenTracker(nativeTokenOps()), nil
}

func newTokenTracker(ops tokenOps) *tokenTracker {
	return &tokenTracker{ops: ops, watchers: make(map[*tokenWatcher]struct{})}
}

func (t *tokenTracker) NewWatcher(info CallerInfo) (Watcher, error) {
	if !info.peerTokenValid || info.PID <= 0 {
		return nil, errors.New("kernel peer token is unavailable")
	}
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.closed {
		return nil, errors.New("tracker has been closed")
	}
	// PD_DAEMON is essential: otherwise closing an observer can kill its target.
	fd, err := t.ops.open(&info.peerToken, spirePDNonOwning|spirePDCloexec)
	if err != nil {
		return nil, fmt.Errorf("open peer process descriptor: %w", err)
	}
	pid, err := t.ops.pid(fd)
	if err != nil || pid != info.PID {
		_ = t.ops.close(fd)
		return nil, fmt.Errorf("peer process descriptor PID mismatch: %d (expected %d): %v", pid, info.PID, err)
	}
	if err := t.ops.check(&info.peerToken); err != nil {
		_ = t.ops.close(fd)
		return nil, fmt.Errorf("check peer process token: %w", err)
	}
	w := &tokenWatcher{tracker: t, token: info.peerToken, pid: info.PID, fd: fd}
	t.watchers[w] = struct{}{}
	return w, nil
}

func (t *tokenTracker) Close() {
	t.mu.Lock()
	defer t.mu.Unlock()
	if t.closed {
		return
	}
	t.closed = true
	for w := range t.watchers {
		w.closeLocked()
	}
}

func (w *tokenWatcher) closeLocked() {
	if w.closed {
		return
	}
	w.closed = true
	delete(w.tracker.watchers, w)
	_ = w.tracker.ops.close(w.fd)
}

func (w *tokenWatcher) Close() {
	w.tracker.mu.Lock()
	defer w.tracker.mu.Unlock()
	w.closeLocked()
}

func (w *tokenWatcher) IsAlive() error {
	w.tracker.mu.Lock()
	defer w.tracker.mu.Unlock()
	if w.closed {
		return errors.New("caller is no longer being watched")
	}
	if err := w.tracker.ops.check(&w.token); err != nil {
		return fmt.Errorf("peer process token is no longer valid: %w", err)
	}
	return nil
}

func (w *tokenWatcher) PID() int32 { return w.pid }
