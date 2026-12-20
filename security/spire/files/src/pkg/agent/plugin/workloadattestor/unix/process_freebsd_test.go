//go:build freebsd

package unix

import (
	"fmt"
	"os"
	"strconv"
	"testing"
	"unsafe"

	"github.com/stretchr/testify/require"
	"golang.org/x/sys/unix"
)

// The FreeBSD process info answers from the kernel for this process.
func TestFreeBSDProcessInfo(t *testing.T) {
	proc, err := newProcessInfo(int32(os.Getpid()))
	require.NoError(t, err)

	uids, err := proc.Uids()
	require.NoError(t, err)
	require.Len(t, uids, 3)
	require.Equal(t, uint32(os.Getuid()), uids[0])
	require.Equal(t, uint32(os.Geteuid()), uids[1])

	gids, err := proc.Gids()
	require.NoError(t, err)
	require.Len(t, gids, 3)
	require.Equal(t, uint32(os.Getgid()), gids[0])
	require.Equal(t, uint32(os.Getegid()), gids[1], "effective GID")

	groups, err := proc.Groups()
	require.NoError(t, err)
	want, err := getgroups()
	require.NoError(t, err)
	// kinfo_proc holds at most 15 supplementary groups after the
	// effective GID.
	if len(want) > 15 {
		want = want[:15]
	}
	require.Equal(t, want, groups)

	exe, err := proc.Exe()
	require.NoError(t, err)
	self, err := os.Executable()
	require.NoError(t, err)
	require.Equal(t, self, exe)
}

func TestFreeBSDProcessInfoNoProcess(t *testing.T) {
	_, err := newProcessInfo(99999999)
	require.Error(t, err)
}

func TestFreeBSDRefusesHostProc(t *testing.T) {
	require.NoError(t, checkPlatformConfig(&Configuration{}))
	t.Setenv("HOST_PROC", "/compat/linux/proc")
	err := checkPlatformConfig(&Configuration{})
	require.EqualError(t, err, fmt.Sprintf("HOST_PROC is not supported on FreeBSD: %s",
		"processes are read with sysctl kern.proc, in the agent's own jail"))
}

// getgroups returns the supplementary groups through getgroups(2), system
// call 595 since FreeBSD 15 (no effective GID).  x/sys's Getgroups uses the
// FreeBSD 14 compat number 79, absent from kernels without COMPAT_FREEBSD14.
func getgroups() ([]string, error) {
	const sysGetgroups = 595
	gids := make([]uint32, 1024)
	n, _, errno := unix.Syscall(sysGetgroups, uintptr(len(gids)), uintptr(unsafe.Pointer(&gids[0])), 0)
	if errno != 0 {
		return nil, errno
	}
	groups := make([]string, 0, n)
	for _, gid := range gids[:n] {
		groups = append(groups, strconv.FormatUint(uint64(gid), 10))
	}
	return groups, nil
}
