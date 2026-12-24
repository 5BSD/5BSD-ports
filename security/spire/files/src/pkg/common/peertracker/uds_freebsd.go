//go:build freebsd

package peertracker

import (
	"errors"
	"fmt"
	"unsafe"

	"golang.org/x/sys/unix"
)

// xucredVersion is XUCRED_VERSION from <sys/ucred.h>.
const xucredVersion = 0

// The getsockopt(2) result is decoded through x/sys's Xucred; refuse to
// build if its size ever differs from the kernel's struct xucred.
var (
	_ [unix.SizeofXucred - unsafe.Sizeof(unix.Xucred{})]byte
	_ [unsafe.Sizeof(unix.Xucred{}) - unix.SizeofXucred]byte
)

// FreeBSD has no LOCAL_PEERPID: the option number the other BSDs use for it
// (0x002) is LOCAL_CREDS, a boolean, on FreeBSD. LOCAL_PEERCRED returns the
// struct xucred the kernel recorded for the peer when the connection was
// established: its effective UID, its effective GID followed by at most
// XU_NGROUPS-1 supplementary groups, and its PID.
func getCallerInfoFromFileDescriptor(fd uintptr) (CallerInfo, error) {
	xucred, err := unix.GetsockoptXucred(int(fd), unix.SOL_LOCAL, unix.LOCAL_PEERCRED)
	if err != nil {
		return CallerInfo{}, fmt.Errorf("failed to get peer credentials from file descriptor: %w", err)
	}
	return callerInfoFromXucred(xucred)
}

func callerInfoFromXucred(x *unix.Xucred) (CallerInfo, error) {
	if x.Version != xucredVersion {
		return CallerInfo{}, fmt.Errorf("unsupported peer credentials version %d", x.Version)
	}
	if x.Ngroups < 1 || int(x.Ngroups) > len(x.Groups) {
		return CallerInfo{}, fmt.Errorf("invalid peer credentials group count %d", x.Ngroups)
	}
	pid := xucredPID(x)
	if pid <= 0 {
		return CallerInfo{}, errors.New("peer credentials carry no process ID")
	}

	groups := make([]uint32, x.Ngroups)
	copy(groups, x.Groups[:x.Ngroups])
	return CallerInfo{
		PID:    pid,
		UID:    x.Uid,
		GID:    x.Groups[0],
		groups: groups,
	}, nil
}

// xucredPID returns cr_pid, which x/sys does not export: it shares a union
// with a pointer at the end of struct xucred.
func xucredPID(x *unix.Xucred) int32 {
	offset := unsafe.Sizeof(*x) - unsafe.Sizeof(uintptr(0))
	return *(*int32)(unsafe.Add(unsafe.Pointer(x), offset))
}
