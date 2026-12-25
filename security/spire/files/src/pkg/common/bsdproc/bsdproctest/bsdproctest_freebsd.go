//go:build freebsd

// Package bsdproctest starts helper processes for the FreeBSD tests of the
// caller check and the unix workload attestor: a child of the test binary
// that, on request, execs another binary or enters a jail, keeping its PID.
// Only test binaries import it.
package bsdproctest

import (
	"io"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"syscall"
	"testing"

	"github.com/stretchr/testify/require"
	"golang.org/x/sys/unix"
)

// ExecPath is the program that the helper of StartExec execs.
const ExecPath = "/bin/cat"

const (
	modeEnv = "SPIRE_5BSD_TEST_HELPER"
	jidEnv  = "SPIRE_5BSD_TEST_HELPER_JID"
)

// When the test binary runs as a helper, the helper's work happens here,
// before the tests start, and never returns.  fd 3 is the write end of a
// pipe whose read end the test holds.  The helper writes one byte to it when
// it runs, and one more once the action has happened.
func init() {
	mode := os.Getenv(modeEnv)
	if mode == "" {
		return
	}
	done := os.NewFile(3, "done")
	notify := func() { _, _ = done.Write([]byte{0}) }
	notify()

	var b [1]byte
	switch mode {
	case "exec":
		// The new image itself reports, by echoing Act's second byte: a
		// descriptor closed by close-on-exec would not do, because the
		// kernel closes it before it changes the exec generation.
		_, _ = os.Stdin.Read(b[:])
		_ = unix.Dup2(3, 1)
		err := syscall.Exec(ExecPath, []string{"cat", "-u"}, os.Environ())
		os.Stderr.WriteString("helper exec: " + err.Error() + "\n")
	case "jail":
		jid, _ := strconv.Atoi(os.Getenv(jidEnv))
		_, _ = os.Stdin.Read(b[:])
		if _, _, errno := unix.Syscall(unix.SYS_JAIL_ATTACH, uintptr(jid), 0, 0); errno != 0 {
			os.Stderr.WriteString("helper jail_attach: " + errno.Error() + "\n")
			os.Exit(2)
		}
		_, _ = os.Stdin.Read(b[:])
		notify()
		_, _ = os.Stdin.Read(b[:])
		os.Exit(0)
	}
	os.Exit(2)
}

// Helper is a running helper process.
type Helper struct {
	cmd   *exec.Cmd
	stdin io.WriteCloser
	done  *os.File
}

func start(t testing.TB, env ...string) *Helper {
	r, w, err := os.Pipe()
	require.NoError(t, err)
	cmd := exec.Command(os.Args[0], "-test.run=^$")
	cmd.Env = append(os.Environ(), env...)
	cmd.ExtraFiles = []*os.File{w}
	stdin, err := cmd.StdinPipe()
	require.NoError(t, err)
	require.NoError(t, cmd.Start())
	w.Close()
	h := &Helper{cmd: cmd, stdin: stdin, done: r}
	t.Cleanup(func() {
		_ = cmd.Process.Kill()
		_ = cmd.Wait()
		r.Close()
	})
	h.wait(t) // The helper's own exec is complete.
	return h
}

// StartExec starts a helper that execs ExecPath when Act is called.
func StartExec(t testing.TB) *Helper {
	return start(t, modeEnv+"=exec")
}

// StartJailAttach starts a helper that enters jail jid when Act is called.
func StartJailAttach(t testing.TB, jid int32) *Helper {
	return start(t, modeEnv+"=jail", jidEnv+"="+strconv.Itoa(int(jid)))
}

// Pid returns the helper's PID, which the action does not change.
func (h *Helper) Pid() int32 {
	return int32(h.cmd.Process.Pid)
}

// Act asks the helper to act and returns once it has.
func (h *Helper) Act(t testing.TB) {
	for range 2 {
		_, err := h.stdin.Write([]byte{0})
		require.NoError(t, err)
	}
	h.wait(t)
}

func (h *Helper) wait(t testing.TB) {
	_, err := io.ReadFull(h.done, make([]byte, 1))
	require.NoError(t, err)
}

// Jail creates a persistent jail sharing the host's root, removed at the
// end of the test, and returns its jid.  The test is skipped unless it
// runs as root.
func Jail(t testing.TB, name string) int32 {
	if os.Geteuid() != 0 {
		t.Skip("creating a jail needs root")
	}
	out, err := exec.Command("/usr/sbin/jail", "-i", "-c", "name="+name, "path=/", "persist").CombinedOutput()
	require.NoError(t, err, string(out))
	t.Cleanup(func() { _ = exec.Command("/usr/sbin/jail", "-r", name).Run() })
	jid, err := strconv.Atoi(strings.TrimSpace(string(out)))
	require.NoError(t, err)
	return int32(jid)
}
