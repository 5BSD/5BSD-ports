//go:build freebsd

package bsdproc

import (
	"os"
	"testing"

	"github.com/spiffe/spire/pkg/common/bsdproc/bsdproctest"
	"github.com/stretchr/testify/require"
	"golang.org/x/sys/unix"
)

func TestReadSelf(t *testing.T) {
	p, err := Read(int32(os.Getpid()))
	require.NoError(t, err)
	require.Equal(t, int32(os.Getpid()), p.PID)
	require.NotZero(t, p.Uniqueid)
	require.Equal(t, uint32(os.Geteuid()), p.UID)
}

// An exec keeps the PID, the start time and the lifetime id and changes the
// exec generation.
func TestExecChangesExecgenOnly(t *testing.T) {
	h := bsdproctest.StartExec(t)
	before, err := Read(h.Pid())
	require.NoError(t, err)
	h.Act(t)
	after, err := Read(h.Pid())
	require.NoError(t, err)
	require.Equal(t, before.Start, after.Start)
	require.Equal(t, before.Uniqueid, after.Uniqueid)
	require.NotEqual(t, before.Execgen, after.Execgen)
}

// Two processes never share a lifetime id.
func TestUniqueidDiffers(t *testing.T) {
	h := bsdproctest.StartExec(t)
	other, err := Read(h.Pid())
	require.NoError(t, err)
	self, err := Read(int32(os.Getpid()))
	require.NoError(t, err)
	require.NotEqual(t, self.Uniqueid, other.Uniqueid)
}

func TestReadNoProcess(t *testing.T) {
	_, err := Read(99999999)
	require.ErrorIs(t, err, unix.ESRCH)
}

func TestPath(t *testing.T) {
	want, err := os.Executable()
	require.NoError(t, err)
	got, err := Path(int32(os.Getpid()))
	require.NoError(t, err)
	require.Equal(t, want, got)

	// A kernel process has no image file.
	_, err = Path(0)
	require.Error(t, err)
}

func TestJailName(t *testing.T) {
	_, err := JailName(0)
	require.Error(t, err)
	const name = "spire-bsdproc-test"
	jid := bsdproctest.Jail(t, name)
	got, err := JailName(jid)
	require.NoError(t, err)
	require.Equal(t, name, got)

	h := bsdproctest.StartJailAttach(t, jid)
	h.Act(t)
	p, err := Read(h.Pid())
	require.NoError(t, err)
	require.Equal(t, jid, p.JID)
}
