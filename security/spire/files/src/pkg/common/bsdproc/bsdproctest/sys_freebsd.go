//go:build freebsd

package bsdproctest

/*
#include <sys/types.h>
#include <sys/capsicum.h>
#include <errno.h>
#include <unistd.h>
*/
import "C"

import (
	"fmt"
	"strconv"
)

// Descriptor states as sys/capsicum.h defines them, for comparing with what
// ReadDescriptorStates returns.
const (
	CapXferNone      = int(C.CAP_XFER_NONE)
	CapCloexecLocked = int(C.CAP_CLOEXEC_LOCKED)
	CapCloforkLocked = int(C.CAP_CLOFORK_LOCKED)
)

// DescriptorStates are a descriptor's 5BSD Boundary states: whether it can
// be passed to another process, and whether close-on-exec and close-on-fork
// are forced.
type DescriptorStates struct {
	Xfer    int
	Cloexec int
	Clofork int
}

// ReadDescriptorStates reads fd's states with cap_xfer_get(2),
// cap_cloexec_get(2) and cap_clofork_get(2) from libsys.
func ReadDescriptorStates(fd uintptr) (DescriptorStates, error) {
	var xfer, cloexec, clofork C.int
	if r, err := C.cap_xfer_get(C.int(fd), &xfer); r != 0 {
		return DescriptorStates{}, fmt.Errorf("cap_xfer_get: %w", err)
	}
	if r, err := C.cap_cloexec_get(C.int(fd), &cloexec); r != 0 {
		return DescriptorStates{}, fmt.Errorf("cap_cloexec_get: %w", err)
	}
	if r, err := C.cap_clofork_get(C.int(fd), &clofork); r != 0 {
		return DescriptorStates{}, fmt.Errorf("cap_clofork_get: %w", err)
	}
	return DescriptorStates{Xfer: int(xfer), Cloexec: int(cloexec), Clofork: int(clofork)}, nil
}

// Getgroups returns the calling process's supplementary groups, as decimal
// strings, from getgroups(2) in libc.  Since FreeBSD 15 that list no longer
// starts with the effective GID.  Go's syscall and golang.org/x/sys/unix still
// call the FreeBSD 14 compatibility system call, which keeps the old layout
// and is absent from a kernel built without COMPAT_FREEBSD14; libc calls the
// current one.
func Getgroups() ([]string, error) {
	max := C.sysconf(C._SC_NGROUPS_MAX)
	if max < 0 {
		return nil, fmt.Errorf("sysconf(_SC_NGROUPS_MAX) failed")
	}
	gids := make([]C.gid_t, max+1)
	n, err := C.getgroups(C.int(len(gids)), &gids[0])
	if n < 0 {
		return nil, fmt.Errorf("getgroups: %w", err)
	}
	groups := make([]string, 0, n)
	for _, gid := range gids[:n] {
		groups = append(groups, strconv.FormatUint(uint64(gid), 10))
	}
	return groups, nil
}
