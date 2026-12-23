//go:build freebsd

// Package bsdharden turns off debugging and core dumps for the SPIRE agent
// and server at start, with procctl(2):
//
//   - PROC_TRACE_CTL_DISABLE: ptrace(2), ktrace(2), procstat -e/-f/-k,
//     truss, gcore and the other views that ask p_candebug() refuse every
//     user but root (root keeps PRIV_DEBUG_DENIED), and the kernel refuses
//     every core dump of the process (P2_NOTRACE), whatever
//     kern.sugid_coredump or RLIMIT_CORE say.  Inherited by fork, reset by
//     exec.
//   - PROC_NO_NEW_PRIVS_CTL: no exec of this process or its children gains
//     privileges from set-user-ID or set-group-ID bits.  Set here, after
//     the daemon's own exec, so that it cannot stop a secure exec that
//     starts the daemon.
//
// Both hold key material (the server's CA and JWT keys, the agent's SVID
// keys), so neither must ever opt in to a core with PROC_GRANTCORE_CTL.
//
// SPIRE_5BSD_ALLOW_TRACE=1 in the environment skips both, for debugging
// with truss or gcore.  Neither binary is set-id, so whoever starts the
// program controls it: root through rc.conf spire_*_env for the services,
// or a user for a CLI run as that user.
package bsdharden

import (
	"fmt"
	"os"
	"unsafe"

	"golang.org/x/sys/unix"
)

// AllowTraceEnv is the escape hatch.
const AllowTraceEnv = "SPIRE_5BSD_ALLOW_TRACE"

// From <sys/procctl.h> and <sys/wait.h> (FreeBSD, not 5BSD-specific).
const (
	pPID                 = 0 // P_PID
	procTraceCtl         = 7
	procTraceStatus      = 8
	procTraceCtlDisable  = 2
	procNoNewPrivsCtl    = 19
	procNoNewPrivsStatus = 20
	procNoNewPrivsEnable = 1
)

func procctl(cmd int, arg *int32) error {
	_, _, errno := unix.Syscall6(unix.SYS_PROCCTL, pPID, uintptr(os.Getpid()), uintptr(cmd),
		uintptr(unsafe.Pointer(arg)), 0, 0)
	if errno != 0 {
		return errno
	}
	return nil
}

// Harden disables tracing and core dumps and sets no_new_privs for this
// process.
func Harden() error {
	arg := int32(procTraceCtlDisable)
	if err := procctl(procTraceCtl, &arg); err != nil {
		return fmt.Errorf("procctl(PROC_TRACE_CTL, PROC_TRACE_CTL_DISABLE): %w", err)
	}
	arg = procNoNewPrivsEnable
	if err := procctl(procNoNewPrivsCtl, &arg); err != nil {
		return fmt.Errorf("procctl(PROC_NO_NEW_PRIVS_CTL, PROC_NO_NEW_PRIVS_ENABLE): %w", err)
	}
	return nil
}

// Init hardens the process unless SPIRE_5BSD_ALLOW_TRACE=1, and exits if
// that fails: a daemon holding keys must not run debuggable by mistake.
func Init(prog string) {
	if os.Getenv(AllowTraceEnv) == "1" {
		return
	}
	if err := Harden(); err != nil {
		fmt.Fprintf(os.Stderr, "%s: %v (set %s=1 to run without this protection)\n", prog, err, AllowTraceEnv)
		os.Exit(1)
	}
}

// Status reports whether tracing is disabled and no_new_privs is set.
func Status() (traceDisabled, noNewPrivs bool, err error) {
	var arg int32
	if err := procctl(procTraceStatus, &arg); err != nil {
		return false, false, err
	}
	traceDisabled = arg == -1
	if err := procctl(procNoNewPrivsStatus, &arg); err != nil {
		return false, false, err
	}
	return traceDisabled, arg == procNoNewPrivsEnable, nil
}
