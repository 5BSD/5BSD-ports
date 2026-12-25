//go:build freebsd

// Package bsdproc reads what the kernel reports about one process on 5BSD:
// its struct kinfo_proc (<sys/user.h>), including the audit token's lifetime
// ID and exec generation, and the path of its image.
package bsdproc

/*
#include <sys/param.h>
#include <sys/jail.h>
#include <sys/sysctl.h>
#include <sys/uio.h>
#include <sys/user.h>
#include <errno.h>
#include <string.h>

static int
spire_kinfo_proc(pid_t pid, struct kinfo_proc *kp)
{
	int mib[] = { CTL_KERN, KERN_PROC, KERN_PROC_PID, pid };
	size_t len = sizeof(*kp);

	if (sysctl(mib, nitems(mib), kp, &len, NULL, 0) != 0)
		return (errno);
	if (len == 0)
		return (ESRCH);
	if (len != sizeof(*kp) || kp->ki_structsize != sizeof(*kp) ||
	    kp->ki_pid != pid)
		return (EPROTO);
	return (0);
}

static int
spire_proc_pathname(pid_t pid, char *path, size_t len)
{
	int mib[] = { CTL_KERN, KERN_PROC, KERN_PROC_PATHNAME, pid };

	if (sysctl(mib, nitems(mib), path, &len, NULL, 0) != 0)
		return (errno);
	// No path: a kernel process, which has no image file.
	if (len <= 1)
		return (ENOENT);
	return (0);
}

static int
spire_jail_name(int jid, char *name, size_t len)
{
	struct iovec iov[] = {
		{ __DECONST(char *, "jid"), sizeof("jid") },
		{ &jid, sizeof(jid) },
		{ __DECONST(char *, "name"), sizeof("name") },
		{ name, len },
	};

	if (jail_get(iov, nitems(iov), 0) < 0)
		return (errno);
	return (0);
}
*/
import "C"

import (
	"errors"
	"fmt"
	"syscall"
	"time"
)

// Proc is a snapshot of a process, taken by the kernel in one step.
type Proc struct {
	PID   int32
	Start time.Time

	// Uniqueid is the audit token's lifetime ID: never reused while the
	// system runs, unlike a PID.
	Uniqueid uint64
	// Execgen is the audit token's exec generation: it changes at every
	// successful execve(2), while the PID and start time stay the same.
	Execgen uint64

	// UID and GID are the effective IDs.
	UID      uint32
	RealUID  uint32
	SavedUID uint32
	GID      uint32
	RealGID  uint32
	SavedGID uint32
	// SupplementaryGroups holds at most KI_NGROUPS-1 (15) groups.
	SupplementaryGroups []uint32

	// JID is 0 for a process in the reader's own jail.
	JID int32
	// Exited is set for a process that has not been waited for yet.
	Exited bool
}

// Read returns a snapshot of the process pid. It fails if the kernel reports
// no audit token, so that callers that rely on it fail closed.
func Read(pid int32) (*Proc, error) {
	var kp C.struct_kinfo_proc
	if e := C.spire_kinfo_proc(C.pid_t(pid), &kp); e != 0 {
		return nil, fmt.Errorf("could not read process %d: %w", pid, syscall.Errno(e))
	}
	if kp.ki_uniqueid == 0 {
		return nil, fmt.Errorf("process %d has no audit token", pid)
	}
	if kp.ki_ngroups < 1 || int(kp.ki_ngroups) > len(kp.ki_groups) {
		return nil, fmt.Errorf("invalid group count %d for process %d", kp.ki_ngroups, pid)
	}

	groups := make([]uint32, 0, len(kp.ki_groups)-1)
	for _, gid := range kp.ki_groups[1:kp.ki_ngroups] {
		groups = append(groups, uint32(gid))
	}
	return &Proc{
		PID:                 int32(kp.ki_pid),
		Start:               time.Unix(int64(kp.ki_start.tv_sec), int64(kp.ki_start.tv_usec)*1000),
		Uniqueid:            uint64(kp.ki_uniqueid),
		Execgen:             uint64(kp.ki_execgen),
		UID:                 uint32(kp.ki_uid),
		RealUID:             uint32(kp.ki_ruid),
		SavedUID:            uint32(kp.ki_svuid),
		GID:                 uint32(kp.ki_groups[0]),
		RealGID:             uint32(kp.ki_rgid),
		SavedGID:            uint32(kp.ki_svgid),
		SupplementaryGroups: groups,
		JID:                 int32(kp.ki_jid),
		Exited:              kp.ki_stat == C.SZOMB,
	}, nil
}

// Path returns the path of the image that the process pid runs.
func Path(pid int32) (string, error) {
	var path [C.MAXPATHLEN]C.char
	if e := C.spire_proc_pathname(C.pid_t(pid), &path[0], C.size_t(len(path))); e != 0 {
		return "", fmt.Errorf("could not read the path of process %d: %w", pid, syscall.Errno(e))
	}
	return C.GoString(&path[0]), nil
}

// JailName returns the name of the jail jid as this process sees it.
func JailName(jid int32) (string, error) {
	if jid <= 0 {
		return "", errors.New("the host has no jail name")
	}
	var name [C.MAXHOSTNAMELEN]C.char
	if e := C.spire_jail_name(C.int(jid), &name[0], C.size_t(len(name))); e != 0 {
		return "", fmt.Errorf("could not read the name of jail %d: %w", jid, syscall.Errno(e))
	}
	return C.GoString(&name[0]), nil
}
