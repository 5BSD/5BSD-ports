//go:build freebsd

package peertracker

import (
	"io"
	"net"
	"path/filepath"
	"syscall"
	"testing"

	"github.com/spiffe/spire/pkg/common/bsdproc/bsdproctest"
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

	want := bsdproctest.DescriptorStates{
		Xfer:    bsdproctest.CapXferNone,
		Cloexec: bsdproctest.CapCloexecLocked,
		Clofork: bsdproctest.CapCloforkLocked,
	}
	for _, d := range []struct {
		what string
		c    syscall.Conn
	}{
		{"listener", l.l.(*net.UnixListener)},
		{"accepted connection", conn.(*Conn).Conn.(*net.UnixConn)},
	} {
		rc, err := d.c.SyscallConn()
		require.NoError(t, err)
		var states bsdproctest.DescriptorStates
		var readErr error
		require.NoError(t, rc.Control(func(fd uintptr) {
			states, readErr = bsdproctest.ReadDescriptorStates(fd)
		}))
		require.NoError(t, readErr, "the %s", d.what)
		require.Equal(t, want, states, "the %s", d.what)
	}
}

// A listener without a descriptor is reported to the caller, which logs it,
// instead of being skipped silently (review 1 L9).
func TestLimitListenerReportsNoDescriptor(t *testing.T) {
	require.ErrorIs(t, limitListener(&net.UnixListener{}), errListenerNoDescriptor)
}
