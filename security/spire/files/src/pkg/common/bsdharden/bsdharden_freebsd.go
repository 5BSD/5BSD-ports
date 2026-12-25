//go:build freebsd

// Package bsdharden turns off debugging and core dumps for the SPIRE agent,
// server and OIDC discovery provider at start, with procctl(2):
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
// All hold key material (the server's CA and JWT keys, the agent's SVID keys,
// the provider's TLS key), so none must ever opt in to a core with
// PROC_GRANTCORE_CTL.
//
// SPIRE_5BSD_ALLOW_TRACE=1 in the environment skips both, for debugging
// with truss or gcore.  No SPIRE binary is set-id, so whoever starts the
// program controls it: root through rc.conf spire_*_env for the services,
// or a user for a CLI run as that user.
package bsdharden

/*
#include <sys/types.h>
#include <sys/procctl.h>
#include <sys/wait.h>
#include <errno.h>
#include <unistd.h>

static int
spire_procctl(int cmd, int *arg)
{
	return (procctl(P_PID, getpid(), cmd, arg) != 0 ? errno : 0);
}
*/
import "C"

import (
	"fmt"
	"os"
	"syscall"
)

// AllowTraceEnv is the escape hatch.
const AllowTraceEnv = "SPIRE_5BSD_ALLOW_TRACE"

func procctl(cmd C.int, arg *C.int) error {
	if e := C.spire_procctl(cmd, arg); e != 0 {
		return syscall.Errno(e)
	}
	return nil
}

// Harden disables tracing and core dumps and sets no_new_privs for this
// process.
func Harden() error {
	arg := C.int(C.PROC_TRACE_CTL_DISABLE)
	if err := procctl(C.PROC_TRACE_CTL, &arg); err != nil {
		return fmt.Errorf("procctl(PROC_TRACE_CTL, PROC_TRACE_CTL_DISABLE): %w", err)
	}
	arg = C.PROC_NO_NEW_PRIVS_ENABLE
	if err := procctl(C.PROC_NO_NEW_PRIVS_CTL, &arg); err != nil {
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
	var arg C.int
	if err := procctl(C.PROC_TRACE_STATUS, &arg); err != nil {
		return false, false, err
	}
	traceDisabled = arg == -1
	if err := procctl(C.PROC_NO_NEW_PRIVS_STATUS, &arg); err != nil {
		return false, false, err
	}
	return traceDisabled, arg == C.PROC_NO_NEW_PRIVS_ENABLE, nil
}
