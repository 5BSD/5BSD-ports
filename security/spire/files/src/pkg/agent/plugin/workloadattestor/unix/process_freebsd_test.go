//go:build freebsd

package unix

import (
	"context"
	"errors"
	"fmt"
	"os"
	"strconv"
	"testing"
	"unsafe"

	workloadattestorv1 "github.com/spiffe/spire-plugin-sdk/proto/spire/plugin/agent/workloadattestor/v1"
	"github.com/spiffe/spire/pkg/common/bsdproc/bsdproctest"
	"github.com/stretchr/testify/require"
	"golang.org/x/sys/unix"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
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

func TestFreeBSDJailedCallersConfig(t *testing.T) {
	for _, v := range []string{"", "refuse", "qualify"} {
		require.NoError(t, checkPlatformConfig(&Configuration{JailedCallers: v}))
	}
	require.EqualError(t, checkPlatformConfig(&Configuration{JailedCallers: "allow"}),
		`jailed_callers must be "refuse" or "qualify", not "allow"`)
}

// The path is refused once the process has made an exec since attestation
// started (the fork-then-exec route to another binary's path and sha256).
func TestFreeBSDExeRefusedAfterExec(t *testing.T) {
	h := bsdproctest.StartExec(t)
	proc, err := newProcessInfo(h.Pid())
	require.NoError(t, err)
	_, err = proc.Exe()
	require.NoError(t, err)

	h.Act(t)
	_, err = proc.Exe()
	require.ErrorContains(t, err, "executed another image")

	// Attested afresh, the new image's path is read.
	proc, err = newProcessInfo(h.Pid())
	require.NoError(t, err)
	exe, err := proc.Exe()
	require.NoError(t, err)
	require.Equal(t, "/bin/sleep", exe)
}

// A caller in the agent's own jail is attested as upstream does.
func TestFreeBSDOwnJailNotHandled(t *testing.T) {
	proc, err := newProcessInfo(int32(os.Getpid()))
	require.NoError(t, err)
	_, done, err := attestPlatform(proc, &Configuration{})
	require.NoError(t, err)
	require.False(t, done)
}

func attestPid(t *testing.T, pid int32, config *Configuration) (*workloadattestorv1.AttestResponse, error) {
	p := New()
	p.config = config
	return p.Attest(context.Background(), &workloadattestorv1.AttestRequest{Pid: pid})
}

func TestFreeBSDJailedCallers(t *testing.T) {
	const name = "spire-unix-attestor-test"
	jid := bsdproctest.Jail(t, name)
	h := bsdproctest.StartJailAttach(t, jid)
	h.Act(t)

	// The default, and "refuse", deny a caller in another jail.
	for _, v := range []string{"", "refuse"} {
		_, err := attestPid(t, h.Pid(), &Configuration{JailedCallers: v, DiscoverWorkloadPath: true})
		require.Equal(t, codes.PermissionDenied, status.Code(err), "jailed_callers=%q: %v", v, err)
		require.ErrorContains(t, err, fmt.Sprintf("caller runs in jail %d", jid))
	}

	// "qualify" emits only jail-qualified selectors.
	resp, err := attestPid(t, h.Pid(), &Configuration{JailedCallers: "qualify", DiscoverWorkloadPath: true})
	require.NoError(t, err)
	require.Equal(t, []string{
		"jail:" + name,
		fmt.Sprintf("jail_uid:%s:%d", name, os.Geteuid()),
		fmt.Sprintf("jail_gid:%s:%d", name, os.Getegid()),
	}, resp.SelectorValues)

	// A jail name that cannot be read fails the attestation.
	defer func(f func(int32) (string, error)) { jailName = f }(jailName)
	jailName = func(int32) (string, error) { return "", errors.New("no such jail") }
	_, err = attestPid(t, h.Pid(), &Configuration{JailedCallers: "qualify"})
	require.Equal(t, codes.Internal, status.Code(err))
}

// The decision follows the jail recorded when attestation started.
func TestFreeBSDJailedCallersSynthetic(t *testing.T) {
	proc, err := newProcessInfo(int32(os.Getpid()))
	require.NoError(t, err)
	ps := proc.(freebsdProcessInfo)
	kp := *ps.kp
	kp.Jid += 1000
	ps.kp = &kp

	_, _, err = attestPlatform(ps, &Configuration{})
	require.Equal(t, codes.PermissionDenied, status.Code(err))

	defer func(f func(int32) (string, error)) { jailName = f }(jailName)
	jailName = func(jid int32) (string, error) {
		require.Equal(t, kp.Jid, jid)
		return "tenant.web", nil
	}
	sel, done, err := attestPlatform(ps, &Configuration{JailedCallers: "qualify"})
	require.NoError(t, err)
	require.True(t, done)
	require.Equal(t, []string{
		"jail:tenant.web",
		fmt.Sprintf("jail_uid:tenant.web:%d", kp.Uid),
		fmt.Sprintf("jail_gid:tenant.web:%d", kp.Groups[0]),
	}, sel)

	_, _, err = attestPlatform(ps, &Configuration{JailedCallers: "bogus"})
	require.Equal(t, codes.Internal, status.Code(err))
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
