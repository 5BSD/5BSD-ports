//go:build freebsd

package unix

import (
	"fmt"
	"strconv"

	"github.com/spiffe/spire/pkg/common/bsdproc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

// Values of the jailed_callers option.
const (
	jailedCallersRefuse  = "refuse"
	jailedCallersQualify = "qualify"
)

// freebsdProcessInfo answers from one snapshot of the process, so that the
// selectors describe a single moment of its life. The peer tracker's IsAlive
// check, made after attestation, then requires the process to still be the
// one that connected.
type freebsdProcessInfo struct {
	proc *bsdproc.Proc
}

func newProcessInfo(pid int32) (processInfo, error) {
	proc, err := bsdproc.Read(pid)
	if err != nil {
		return nil, err
	}
	return freebsdProcessInfo{proc: proc}, nil
}

// Uids returns the real, effective and saved user IDs.
func (ps freebsdProcessInfo) Uids() ([]uint32, error) {
	return []uint32{ps.proc.RealUID, ps.proc.UID, ps.proc.SavedUID}, nil
}

// Gids returns the real, effective and saved group IDs.
func (ps freebsdProcessInfo) Gids() ([]uint32, error) {
	return []uint32{ps.proc.RealGID, ps.proc.GID, ps.proc.SavedGID}, nil
}

// Groups returns the supplementary group IDs. The kernel reports at most 15.
func (ps freebsdProcessInfo) Groups() ([]string, error) {
	groups := make([]string, 0, len(ps.proc.SupplementaryGroups))
	for _, gid := range ps.proc.SupplementaryGroups {
		groups = append(groups, strconv.FormatUint(uint64(gid), 10))
	}
	return groups, nil
}

// Exe returns the path of the process's image. It fails if the process has
// made an exec, or the PID names another process, since the snapshot.
func (ps freebsdProcessInfo) Exe() (string, error) {
	path, err := bsdproc.Path(ps.proc.PID)
	if err != nil {
		return "", err
	}
	now, err := bsdproc.Read(ps.proc.PID)
	if err != nil {
		return "", err
	}
	if now.Uniqueid != ps.proc.Uniqueid {
		return "", fmt.Errorf("process %d is no longer the attested process", ps.proc.PID)
	}
	if now.Execgen != ps.proc.Execgen {
		return "", fmt.Errorf("process %d executed another image during attestation", ps.proc.PID)
	}
	return path, nil
}

// NamespacedExe is used on Linux only.
func (freebsdProcessInfo) NamespacedExe() string {
	return ""
}

// jailName is a hook for tests.
var jailName = bsdproc.JailName

// attestPlatform answers for a caller in another jail than the agent. A
// caller in the agent's own jail is attested as on other systems (done is
// false). For any other caller, "refuse" (the default) denies the request,
// and "qualify" returns only selectors that name the jail: jail:<name>,
// jail_uid:<name>:<uid> and jail_gid:<name>:<gid>, never the plain ones that
// an entry for this host names.
func attestPlatform(proc processInfo, config *Configuration) (selectorValues []string, done bool, err error) {
	ps, ok := proc.(freebsdProcessInfo)
	if !ok || ps.proc.JID == 0 {
		return nil, false, nil
	}
	switch config.JailedCallers {
	case "", jailedCallersRefuse:
		return nil, false, status.Errorf(codes.PermissionDenied,
			"caller runs in jail %d, not in the agent's own jail (jailed_callers = %q)", ps.proc.JID, jailedCallersRefuse)
	case jailedCallersQualify:
		name, err := jailName(ps.proc.JID)
		if err != nil {
			return nil, false, status.Errorf(codes.Internal, "jail name lookup: %v", err)
		}
		return []string{
			makeSelectorValue("jail", name),
			makeSelectorValue("jail_uid", fmt.Sprintf("%s:%d", name, ps.proc.UID)),
			makeSelectorValue("jail_gid", fmt.Sprintf("%s:%d", name, ps.proc.GID)),
		}, true, nil
	default:
		return nil, false, status.Errorf(codes.Internal, "invalid jailed_callers %q", config.JailedCallers)
	}
}

// checkPlatformConfig refuses values of the platform's own options.
func checkPlatformConfig(config *Configuration) error {
	switch config.JailedCallers {
	case "", jailedCallersRefuse, jailedCallersQualify:
		return nil
	default:
		return fmt.Errorf("jailed_callers must be %q or %q, not %q", jailedCallersRefuse, jailedCallersQualify, config.JailedCallers)
	}
}
