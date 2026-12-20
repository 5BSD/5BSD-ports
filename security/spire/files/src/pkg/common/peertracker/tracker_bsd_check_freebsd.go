//go:build freebsd

package peertracker

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"
	"slices"

	"github.com/shirou/gopsutil/v4/process"
	"golang.org/x/sys/unix"
)

// callerCheck reports an error if the process holding the watched PID is no
// longer the one that made the connection.
type callerCheck func() error

const procZombie = 5 // SZOMB in <sys/proc.h>

// newCallerCheck mirrors the Linux tracker: it records the start time of
// the process holding the PID now, and the returned check requires that the
// process still has that start time and still has the effective UID and the
// groups (effective GID first) that LOCAL_PEERCRED recorded at connect time.
// As on Linux, a PID reused before this snapshot is not detected unless the
// new process runs with different credentials.
func newCallerCheck(info CallerInfo) (callerCheck, error) {
	if len(info.groups) == 0 {
		return nil, errors.New("caller groups are unknown")
	}
	kp, err := kinfoProc(info.PID)
	if err != nil {
		return nil, err
	}
	start := kp.Start

	return func() error {
		kp, err := kinfoProc(info.PID)
		if err != nil {
			return err
		}
		return matchCaller(kp, start, info)
	}, nil
}

func matchCaller(kp *process.KinfoProc, start process.Timeval, info CallerInfo) error {
	if kp.Start != start {
		return fmt.Errorf("process start time %d.%06d does not match original caller %d.%06d",
			kp.Start.Sec, kp.Start.Usec, start.Sec, start.Usec)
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
// XU_NGROUPS-1 supplementary groups as the struct xucred of LOCAL_PEERCRED.
func kinfoProc(pid int32) (*process.KinfoProc, error) {
	buf, err := unix.SysctlRaw("kern.proc.pid", int(pid))
	if err != nil {
		return nil, fmt.Errorf("could not read process %d: %w", pid, err)
	}
	var kp process.KinfoProc
	if len(buf) != binary.Size(kp) {
		return nil, fmt.Errorf("unexpected kinfo_proc size %d for process %d", len(buf), pid)
	}
	if err := binary.Read(bytes.NewReader(buf), binary.NativeEndian, &kp); err != nil {
		return nil, fmt.Errorf("could not decode process %d: %w", pid, err)
	}
	if int(kp.Structsize) != len(buf) || kp.Pid != pid {
		return nil, fmt.Errorf("unexpected kinfo_proc for process %d", pid)
	}
	return &kp, nil
}
