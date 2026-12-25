//go:build freebsd

package peertracker

import (
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"testing"
	"unsafe"

	"github.com/spiffe/spire/pkg/common/bsdproc"
	"github.com/spiffe/spire/pkg/common/bsdproc/bsdproctest"
	"github.com/stretchr/testify/require"
	"golang.org/x/sys/unix"
)

func setXucredPID(x *unix.Xucred, pid int32) {
	offset := unsafe.Sizeof(*x) - unsafe.Sizeof(uintptr(0))
	*(*int32)(unsafe.Add(unsafe.Pointer(x), offset)) = pid
}

func TestCallerInfoFromXucred(t *testing.T) {
	valid := func() *unix.Xucred {
		x := &unix.Xucred{Uid: 1001, Ngroups: 3}
		x.Groups[0], x.Groups[1], x.Groups[2] = 1002, 5, 20
		setXucredPID(x, 4242)
		return x
	}

	info, err := callerInfoFromXucred(valid())
	require.NoError(t, err)
	require.Equal(t, CallerInfo{PID: 4242, UID: 1001, GID: 1002, groups: []uint32{1002, 5, 20}}, info)

	for name, mutate := range map[string]func(*unix.Xucred){
		"version":      func(x *unix.Xucred) { x.Version = 1 },
		"no groups":    func(x *unix.Xucred) { x.Ngroups = 0 },
		"too many":     func(x *unix.Xucred) { x.Ngroups = 17 },
		"negative":     func(x *unix.Xucred) { x.Ngroups = -1 },
		"no pid":       func(x *unix.Xucred) { setXucredPID(x, 0) },
		"negative pid": func(x *unix.Xucred) { setXucredPID(x, -1) },
	} {
		t.Run(name, func(t *testing.T) {
			x := valid()
			mutate(x)
			_, err := callerInfoFromXucred(x)
			require.Error(t, err)
		})
	}
}

// LOCAL_PEERCRED on an accepted connection names the connecting process:
// here this process.
func TestLocalPeercredAccepted(t *testing.T) {
	info, err := getSelfInfo(t)
	require.NoError(t, err)
	require.Equal(t, int32(os.Getpid()), info.PID)
	require.Equal(t, uint32(os.Geteuid()), info.UID)
	require.Equal(t, uint32(os.Getegid()), info.GID)

	proc, err := bsdproc.Read(int32(os.Getpid()))
	require.NoError(t, err)
	require.Equal(t, append([]uint32{proc.GID}, proc.SupplementaryGroups...), info.groups)
}

// The option LOCAL_PEERPID has on other BSDs is LOCAL_CREDS on FreeBSD; a
// listening socket has no peer, so LOCAL_PEERCRED must fail there.
func TestLocalPeercredUnconnected(t *testing.T) {
	fd, err := unix.Socket(unix.AF_UNIX, unix.SOCK_STREAM, 0)
	require.NoError(t, err)
	defer unix.Close(fd)

	_, err = getCallerInfoFromFileDescriptor(uintptr(fd))
	require.ErrorIs(t, err, unix.ENOTCONN)
}

func TestCallerCheck(t *testing.T) {
	self, err := getSelfInfo(t)
	require.NoError(t, err)

	check, err := newCallerCheck(self)
	require.NoError(t, err)
	require.NoError(t, check())

	original, err := bsdproc.Read(self.PID)
	require.NoError(t, err)
	require.NoError(t, matchCaller(original, original, self))

	for name, tt := range map[string]struct {
		mutate func(current *bsdproc.Proc)
		expect string
	}{
		"other process": {func(p *bsdproc.Proc) { p.Uniqueid++ }, "new process detected"},
		"exited":        {func(p *bsdproc.Proc) { p.Exited = true }, "caller exit detected"},
		"exec":          {func(p *bsdproc.Proc) { p.Execgen++ }, "executed another image"},
		"jail":          {func(p *bsdproc.Proc) { p.JID++ }, "process jail"},
		"uid":           {func(p *bsdproc.Proc) { p.UID++ }, "process uid"},
		"gid":           {func(p *bsdproc.Proc) { p.GID++ }, "process groups"},
		"more groups": {func(p *bsdproc.Proc) {
			p.SupplementaryGroups = append(slices.Clone(p.SupplementaryGroups), 4242)
		}, "process groups"},
	} {
		t.Run(name, func(t *testing.T) {
			current := *original
			tt.mutate(&current)
			require.ErrorContains(t, matchCaller(&current, original, self), tt.expect)
		})
	}

	_, err = newCallerCheck(CallerInfo{PID: self.PID, UID: self.UID})
	require.Error(t, err)
}

// A caller that execs another binary after the accept keeps its PID, start
// time and credentials, and is refused (the fork-then-exec route to another
// binary's path and sha256 selectors).
func TestCallerCheckRefusesExec(t *testing.T) {
	self, err := getSelfInfo(t)
	require.NoError(t, err)

	h := bsdproctest.StartExec(t)
	info := self
	info.PID = h.Pid()

	check, err := newCallerCheck(info)
	require.NoError(t, err)
	require.NoError(t, check())

	h.Act(t)
	require.ErrorContains(t, check(), "executed another image")
}

// A caller moved into a jail after the accept is refused.
func TestCallerCheckRefusesJailAttach(t *testing.T) {
	self, err := getSelfInfo(t)
	require.NoError(t, err)
	jid := bsdproctest.Jail(t, "spire-peertracker-test")

	h := bsdproctest.StartJailAttach(t, jid)
	info := self
	info.PID = h.Pid()

	check, err := newCallerCheck(info)
	require.NoError(t, err)
	require.NoError(t, check())

	h.Act(t)
	require.ErrorContains(t, check(), "jail")
}

func TestCallerCheckExitedProcess(t *testing.T) {
	self, err := getSelfInfo(t)
	require.NoError(t, err)

	cmd := exec.Command("/bin/sleep", "60")
	require.NoError(t, cmd.Start())
	info := self
	info.PID = int32(cmd.Process.Pid)

	check, err := newCallerCheck(info)
	require.NoError(t, err)
	require.NoError(t, check())

	require.NoError(t, cmd.Process.Kill())
	_ = cmd.Wait()
	require.EqualError(t, check(), "caller exit detected: process does not exist")

	_, err = newCallerCheck(info)
	require.Error(t, err)
}

// getSelfInfo connects to a listener of its own and reads LOCAL_PEERCRED
// from the accepted end, as the Workload API listener does.
func getSelfInfo(t *testing.T) (CallerInfo, error) {
	path := filepath.Join(t.TempDir(), "peercred.sock")
	l, err := net.ListenUnix("unix", &net.UnixAddr{Net: "unix", Name: path})
	if err != nil {
		return CallerInfo{}, err
	}
	defer l.Close()
	c, err := net.Dial("unix", path)
	if err != nil {
		return CallerInfo{}, err
	}
	defer c.Close()
	s, err := l.AcceptUnix()
	if err != nil {
		return CallerInfo{}, err
	}
	defer s.Close()
	return CallerFromUDSConn(s)
}
