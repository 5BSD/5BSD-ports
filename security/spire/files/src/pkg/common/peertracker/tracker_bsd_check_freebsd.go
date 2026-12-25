//go:build freebsd

package peertracker

import (
	"errors"
	"fmt"
	"slices"

	"github.com/spiffe/spire/pkg/common/bsdproc"
	"golang.org/x/sys/unix"
)

// callerCheck reports an error if the process holding the watched PID is no
// longer the one that made the connection.
type callerCheck func() error

// newCallerCheck records the process that holds the PID now, at accept. The
// returned check requires that the same process still holds it and still runs
// the same image in the same jail, and that it has the effective UID and the
// groups that LOCAL_PEERCRED recorded at connect.
//
// The lifetime ID is never reused, so a PID reused after the accept is
// refused exactly. The exec generation refuses a caller that execs another
// binary after the accept: the path and sha256 selectors read for the PID
// would be those of the new binary, while the connection belongs to whoever
// shares the socket. A PID reused, or an exec made, between connect(2) and
// this snapshot is not detected.
func newCallerCheck(info CallerInfo) (callerCheck, error) {
	if len(info.groups) == 0 {
		return nil, errors.New("caller groups are unknown")
	}
	original, err := bsdproc.Read(info.PID)
	if err != nil {
		return nil, err
	}

	return func() error {
		current, err := bsdproc.Read(info.PID)
		switch {
		case errors.Is(err, unix.ESRCH):
			return errors.New("caller exit detected: process does not exist")
		case err != nil:
			return fmt.Errorf("could not check caller: %w", err)
		}
		return matchCaller(current, original, info)
	}, nil
}

func matchCaller(current, original *bsdproc.Proc, info CallerInfo) error {
	switch {
	case current.Uniqueid != original.Uniqueid:
		return fmt.Errorf("new process detected: process lifetime ID %d does not match original caller %d",
			current.Uniqueid, original.Uniqueid)
	case current.Exited:
		return errors.New("caller exit detected: process has exited")
	case current.Execgen != original.Execgen:
		return errors.New("caller executed another image after the connection was accepted")
	case current.JID != original.JID:
		return fmt.Errorf("caller changed: process jail %d does not match original caller %d", current.JID, original.JID)
	case current.UID != info.UID:
		return fmt.Errorf("caller changed: process uid %d does not match original caller %d", current.UID, info.UID)
	case current.GID != info.groups[0] || !slices.Equal(current.SupplementaryGroups, info.groups[1:]):
		return fmt.Errorf("caller changed: process groups %d %d do not match original caller %d",
			current.GID, current.SupplementaryGroups, info.groups)
	}
	return nil
}
