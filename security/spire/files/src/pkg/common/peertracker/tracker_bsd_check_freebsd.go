//go:build freebsd

package peertracker

import (
	"errors"
	"fmt"
	"slices"

	"github.com/spiffe/spire/pkg/common/bsdproc"
)

// callerCheck reports an error if the process holding the watched PID is no
// longer the one that made the connection.
type callerCheck func() error

const procZombie = 5 // SZOMB in <sys/proc.h>

// callerSnapshot is what identifies the caller when the connection is
// accepted.
type callerSnapshot struct {
	start    [2]int64 // ki_start: seconds, microseconds
	uniqueid uint64   // audit token lifetime id (5BSD)
	execgen  uint64   // audit token exec generation (5BSD)
	jid      int32    // ki_jid
}

func snapshotOf(kp *bsdproc.Proc) callerSnapshot {
	return callerSnapshot{
		start:    [2]int64{kp.Start.Sec, kp.Start.Usec},
		uniqueid: kp.Uniqueid,
		execgen:  kp.Execgen,
		jid:      kp.Jid,
	}
}

// newCallerCheck records what identifies the process holding the PID now
// (at accept): its start time, as the Linux tracker does, 5BSD's audit
// token fields of kinfo_proc (ki_uniqueid and ki_execgen), and its jail.
// The returned check requires that the process still has them, and still
// has the effective UID and the groups (effective GID first) that
// LOCAL_PEERCRED recorded at connect time.
//
// ki_uniqueid is never reused while the system runs, so a PID reused after
// the accept is refused exactly.  ki_execgen changes at every execve(2), so
// a caller that execs another binary after the accept is refused: the path
// and sha256 selectors read for the PID would otherwise be those of the new
// binary while the connection belongs to whoever shares the socket.  A PID
// reused, or an exec made, between connect(2) and this snapshot is not
// detected: the kernel records no audit token at connect.  A process can
// enter a jail but never leave one; a changed jid is refused.
func newCallerCheck(info CallerInfo) (callerCheck, error) {
	if len(info.groups) == 0 {
		return nil, errors.New("caller groups are unknown")
	}
	kp, err := kinfoProc(info.PID)
	if err != nil {
		return nil, err
	}
	snap := snapshotOf(kp)

	return func() error {
		kp, err := kinfoProc(info.PID)
		if err != nil {
			return err
		}
		return matchCaller(kp, snap, info)
	}, nil
}

func matchCaller(kp *bsdproc.Proc, snap callerSnapshot, info CallerInfo) error {
	if kp.Uniqueid != snap.uniqueid {
		return fmt.Errorf("process lifetime id %d does not match original caller %d", kp.Uniqueid, snap.uniqueid)
	}
	if start := [2]int64{kp.Start.Sec, kp.Start.Usec}; start != snap.start {
		return fmt.Errorf("process start time %d.%06d does not match original caller %d.%06d",
			start[0], start[1], snap.start[0], snap.start[1])
	}
	if kp.Execgen != snap.execgen {
		return fmt.Errorf("process executed another image after the connection was accepted (exec generation %d, was %d)",
			kp.Execgen, snap.execgen)
	}
	if kp.Jid != snap.jid {
		return fmt.Errorf("process jail %d does not match original caller %d", kp.Jid, snap.jid)
	}
	if kp.Stat == procZombie {
		return errors.New("process has exited")
	}
	if kp.Uid != info.UID {
		return fmt.Errorf("process uid %d does not match original caller %d", kp.Uid, info.UID)
	}
	if kp.Ngroups < 1 || int(kp.Ngroups) > len(kp.Groups) {
		return fmt.Errorf("invalid process group count %d", kp.Ngroups)
	}
	if groups := kp.Groups[:kp.Ngroups]; !slices.Equal(groups, info.groups) {
		return fmt.Errorf("process groups %v do not match original caller %v", groups, info.groups)
	}
	return nil
}

// kinfoProc reads the kernel's struct kinfo_proc for pid (sysctl
// kern.proc.pid.<pid>), which carries the same effective GID and first
// XU_NGROUPS-1 supplementary groups as the struct xucred of LOCAL_PEERCRED,
// and on 5BSD the audit token fields.
func kinfoProc(pid int32) (*bsdproc.Proc, error) {
	return bsdproc.Read(pid)
}
