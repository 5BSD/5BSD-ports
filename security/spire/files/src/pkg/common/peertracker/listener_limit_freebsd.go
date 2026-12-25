//go:build freebsd

package peertracker

/*
#include <sys/types.h>
#include <sys/capsicum.h>
#include <errno.h>
#include <fcntl.h>

// The capability rights of the Workload API (and server API) listener.
// Sockets accepted from it inherit them (rights(4)).
static int
spire_limit_listener(int fd)
{
	cap_rights_t rights;

	cap_rights_init(&rights, CAP_ACCEPT, CAP_EVENT, CAP_READ, CAP_WRITE,
	    CAP_SHUTDOWN, CAP_GETSOCKOPT, CAP_SETSOCKOPT, CAP_GETPEERNAME,
	    CAP_GETSOCKNAME, CAP_FCNTL);
	if (cap_rights_limit(fd, &rights) != 0)
		return (errno);
	if (cap_fcntls_limit(fd, CAP_FCNTL_GETFL | CAP_FCNTL_SETFL) != 0)
		return (errno);
	return (0);
}

// 5BSD Boundary rights: the descriptor can never be passed to another
// process and is closed at fork and at exec, whatever later code asks.
static int
spire_lock_states(int fd)
{
	if (cap_xfer_limit(fd, CAP_XFER_NONE) != 0)
		return (errno);
	if (cap_clofork_limit(fd, CAP_CLOFORK_LOCKED) != 0)
		return (errno);
	if (cap_cloexec_limit(fd, CAP_CLOEXEC_LOCKED) != 0)
		return (errno);
	return (0);
}
*/
import "C"

import (
	"errors"
	"fmt"
	"net"
	"syscall"
)

// errListenerNoDescriptor reports a listener that has no descriptor to limit
// (a zero UnixListener, as upstream's tests build).  The caller logs it and
// keeps the listener: no real listener is ever such a value.
var errListenerNoDescriptor = errors.New("listener has no descriptor; capability rights and descriptor states not applied")

// limitListener limits the listener's capability rights to what accepting
// and serving a connection needs (accept4, kevent, read, write, shutdown,
// getsockopt for LOCAL_PEERCRED, getsockname, F_GETFL/F_SETFL), and locks
// its descriptor states.  Accepted sockets inherit the rights, not the
// states (limitAcceptedConn locks those).  This is defense in depth against
// misuse of these descriptors by the daemon's own code: outside capability
// mode the process can still open the socket path again.
func limitListener(l *net.UnixListener) error {
	// A zero UnixListener (upstream's tests use one whose Accept fails)
	// has no descriptor to limit; SyscallConn reports EINVAL for it.
	if _, err := l.SyscallConn(); errors.Is(err, syscall.EINVAL) {
		return errListenerNoDescriptor
	}
	return controlFD(l, "listener", func(fd int) C.int {
		if e := C.spire_limit_listener(C.int(fd)); e != 0 {
			return e
		}
		return C.spire_lock_states(C.int(fd))
	})
}

// limitAcceptedConn locks the descriptor states of an accepted connection:
// no transfer, close-on-fork and close-on-exec, all locked.
func limitAcceptedConn(conn net.Conn) error {
	sc, ok := conn.(syscall.Conn)
	if !ok {
		return fmt.Errorf("connection %T has no descriptor", conn)
	}
	return controlFD(sc, "connection", func(fd int) C.int {
		return C.spire_lock_states(C.int(fd))
	})
}

func controlFD(sc syscall.Conn, what string, f func(fd int) C.int) error {
	rc, err := sc.SyscallConn()
	if err != nil {
		return err
	}
	var e C.int
	if err := rc.Control(func(fd uintptr) { e = f(int(fd)) }); err != nil {
		return err
	}
	if e != 0 {
		return fmt.Errorf("could not limit %s descriptor: %w", what, syscall.Errno(e))
	}
	return nil
}
