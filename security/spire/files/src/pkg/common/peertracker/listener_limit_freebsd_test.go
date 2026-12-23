//go:build freebsd

package peertracker

import (
	"io"
	"net"
	"path/filepath"
	"syscall"
	"testing"
	"unsafe"

	"github.com/stretchr/testify/require"
	"golang.org/x/sys/unix"
)

func fdRights(t *testing.T, c syscall.Conn) *unix.CapRights {
	rc, err := c.SyscallConn()
	require.NoError(t, err)
	var rights *unix.CapRights
	var rerr error
	require.NoError(t, rc.Control(func(fd uintptr) { rights, rerr = unix.CapRightsGet(fd) }))
	require.NoError(t, rerr)
	return rights
}

func isSet(t *testing.T, rights *unix.CapRights, r uint64) bool {
	set, err := unix.CapRightsIsSet(rights, []uint64{r})
	require.NoError(t, err)
	return set
}

// The listener's rights are limited, accepted sockets inherit them, an
// accepted socket cannot be passed with SCM_RIGHTS, and a connection
// still carries data both ways.
func TestListenerLimits(t *testing.T) {
	path := filepath.Join(t.TempDir(), "limits.sock")
	lf := ListenerFactory{}
	l, err := lf.ListenUnix("unix", &net.UnixAddr{Net: "unix", Name: path})
	require.NoError(t, err)
	defer l.Close()

	ul := l.l.(*net.UnixListener)
	lr := fdRights(t, ul)
	require.True(t, isSet(t, lr, unix.CAP_ACCEPT))
	require.True(t, isSet(t, lr, unix.CAP_GETSOCKOPT))
	require.False(t, isSet(t, lr, unix.CAP_BIND))
	require.False(t, isSet(t, lr, unix.CAP_CONNECT))
	require.False(t, isSet(t, lr, unix.CAP_FCHMOD))

	client, err := net.Dial("unix", path)
	require.NoError(t, err)
	defer client.Close()
	conn, err := l.Accept()
	require.NoError(t, err)
	defer conn.Close()

	inner := conn.(*Conn).Conn.(*net.UnixConn)
	cr := fdRights(t, inner)
	require.True(t, isSet(t, cr, unix.CAP_READ))
	require.True(t, isSet(t, cr, unix.CAP_WRITE))
	require.False(t, isSet(t, cr, unix.CAP_CONNECT))

	pair, err := unix.Socketpair(unix.AF_UNIX, unix.SOCK_STREAM, 0)
	require.NoError(t, err)
	defer unix.Close(pair[0])
	defer unix.Close(pair[1])
	rc, err := inner.SyscallConn()
	require.NoError(t, err)
	var serr error
	require.NoError(t, rc.Control(func(fd uintptr) {
		serr = unix.Sendmsg(pair[0], []byte{0}, unix.UnixRights(int(fd)), nil, 0)
	}))
	require.ErrorIs(t, serr, unix.ENOTCAPABLE)

	_, err = client.Write([]byte("ping"))
	require.NoError(t, err)
	buf := make([]byte, 4)
	_, err = io.ReadFull(conn, buf)
	require.NoError(t, err)
	_, err = conn.Write(buf)
	require.NoError(t, err)
	_, err = io.ReadFull(client, buf)
	require.NoError(t, err)
	require.Equal(t, "ping", string(buf))
}

// 5BSD's descriptor-state getters (sys/kern/syscalls.master), called by
// number because the build host's libc may predate them, and the states they
// report (sys/sys/capsicum.h).
const (
	sysCapXferGet    = 1032
	sysCapCloexecGet = 1033
	sysCapCloforkGet = 1034

	capXferNone      = 2 // CAP_XFER_NONE
	capCloexecLocked = 1 // CAP_CLOEXEC_LOCKED
	capCloforkLocked = 1 // CAP_CLOFORK_LOCKED
)

// The listener and every accepted connection carry the locked descriptor
// states that limitListener and limitAcceptedConn set: no transfer,
// close-on-exec and close-on-fork, all locked (review 1 L3: the accepted
// socket's close-on-exec and close-on-fork locks were set but not checked).
func TestDescriptorStatesLocked(t *testing.T) {
	path := filepath.Join(t.TempDir(), "states.sock")
	lf := ListenerFactory{}
	l, err := lf.ListenUnix("unix", &net.UnixAddr{Net: "unix", Name: path})
	require.NoError(t, err)
	defer l.Close()
	client, err := net.Dial("unix", path)
	require.NoError(t, err)
	defer client.Close()
	conn, err := l.Accept()
	require.NoError(t, err)
	defer conn.Close()

	for _, d := range []struct {
		what string
		c    syscall.Conn
	}{
		{"listener", l.l.(*net.UnixListener)},
		{"accepted connection", conn.(*Conn).Conn.(*net.UnixConn)},
	} {
		rc, err := d.c.SyscallConn()
		require.NoError(t, err)
		for _, g := range []struct {
			name string
			nr   uintptr
			want int32
		}{
			{"cap_xfer_get", sysCapXferGet, capXferNone},
			{"cap_cloexec_get", sysCapCloexecGet, capCloexecLocked},
			{"cap_clofork_get", sysCapCloforkGet, capCloforkLocked},
		} {
			var state int32
			var errno syscall.Errno
			require.NoError(t, rc.Control(func(fd uintptr) {
				_, _, errno = unix.Syscall(g.nr, fd, uintptr(unsafe.Pointer(&state)), 0)
			}))
			if errno == unix.ENOSYS {
				t.Skipf("this kernel has no %s (syscall %d): the states cannot be read", g.name, g.nr)
			}
			require.Zero(t, errno, "%s on the %s", g.name, d.what)
			require.Equal(t, g.want, state, "%s on the %s", g.name, d.what)
		}
	}
}

// A listener without a descriptor is reported to the caller, which logs it,
// instead of being skipped silently (review 1 L9).
func TestLimitListenerReportsNoDescriptor(t *testing.T) {
	require.ErrorIs(t, limitListener(&net.UnixListener{}), errListenerNoDescriptor)
}
