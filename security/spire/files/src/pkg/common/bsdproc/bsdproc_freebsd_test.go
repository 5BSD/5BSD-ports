//go:build freebsd

package bsdproc

import (
	"os"
	"testing"

	"github.com/spiffe/spire/pkg/common/bsdproc/bsdproctest"
	"github.com/stretchr/testify/require"
)

func TestReadSelf(t *testing.T) {
	p, err := Read(int32(os.Getpid()))
	require.NoError(t, err)
	require.Equal(t, int32(os.Getpid()), p.Pid)
	require.NotZero(t, p.Uniqueid)
	require.Equal(t, uint32(os.Geteuid()), p.Uid)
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

func TestDecodeRefusesNoToken(t *testing.T) {
	buf, err := readRaw(int32(os.Getpid()))
	require.NoError(t, err)
	_, err = decode(buf[:len(buf)-1], int32(os.Getpid()))
	require.ErrorContains(t, err, "size")
	for i := tailOffset; i < uintptr(len(buf)); i++ {
		buf[i] = 0
	}
	_, err = decode(buf, int32(os.Getpid()))
	require.ErrorContains(t, err, "no audit token")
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
	require.Equal(t, jid, p.Jid)
}
