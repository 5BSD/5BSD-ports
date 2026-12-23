//go:build freebsd

package unix

import (
	"errors"
	"fmt"
	"os"
	"strconv"
	"sync"

	"github.com/shirou/gopsutil/v4/process"
	"github.com/spiffe/spire/pkg/common/bsdproc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

// Values of the jailed_callers option.
const (
	jailedCallersRefuse  = "refuse"
	jailedCallersQualify = "qualify"
)

// freebsdProcessInfo reads the process through sysctl(3) kern.proc
// (gopsutil): the effective UID and GID and the groups from kinfo_proc, the
// path from KERN_PROC_PATHNAME. The peer tracker's IsAlive check, made
// after attestation, requires the UID and groups to equal the ones the
// kernel recorded with LOCAL_PEERCRED when the workload connected, and the
// process to have made no exec since the connection was accepted.
type freebsdProcessInfo struct {
	PSProcessInfo

	// kp is the process's kinfo_proc when attestation started, with
	// 5BSD's audit token fields.
	kp *bsdproc.Proc
}

func newProcessInfo(pid int32) (processInfo, error) {
	kp, err := bsdproc.Read(pid)
	if err != nil {
		return nil, err
	}
	p, err := process.NewProcess(pid)
	if err != nil {
		return nil, err
	}
	return freebsdProcessInfo{PSProcessInfo: PSProcessInfo{p}, kp: kp}, nil
}

// Exe returns the path of the process's image.  It fails if the process
// has made an exec (or the PID names another process) since attestation
// started, so the path names the image the process ran when it was
// attested.  The sha256 is computed later from that name, as upstream does:
// a file renamed over the name in between is hashed instead (README.5BSD).
func (ps freebsdProcessInfo) Exe() (string, error) {
	exe, err := ps.Process.Exe()
	if err != nil {
		return "", err
	}
	kp, err := bsdproc.Read(ps.Pid)
	if err != nil {
		return "", err
	}
	if kp.Uniqueid != ps.kp.Uniqueid {
		return "", fmt.Errorf("process %d is no longer the attested process", ps.Pid)
	}
	if kp.Execgen != ps.kp.Execgen {
		return "", fmt.Errorf("process %d executed another image during attestation", ps.Pid)
	}
	return exe, nil
}

// Groups returns the supplementary group IDs: kinfo_proc's group list after
// the effective GID. kinfo_proc, like struct xucred, holds at most 16 groups
// including the effective GID, so at most 15 supplementary groups are seen.
func (ps freebsdProcessInfo) Groups() ([]string, error) {
	gids, err := ps.Process.Groups()
	if err != nil {
		return nil, err
	}
	if len(gids) == 0 {
		return nil, errors.New("no groups for process")
	}
	groups := make([]string, 0, len(gids)-1)
	for _, gid := range gids[1:] {
		groups = append(groups, strconv.FormatUint(uint64(gid), 10))
	}
	return groups, nil
}

// agentJail is the agent's own jail as kinfo_proc reports it.  The kernel
// reports jail 0 for a process in the reader's own jail, so this is always
// 0, on the host and in a jail alike; a caller with any other jid runs in
// another (child) jail.
var agentJail = sync.OnceValues(func() (int32, error) {
	kp, err := bsdproc.Read(int32(os.Getpid()))
	if err != nil {
		return 0, err
	}
	return kp.Jid, nil
})

// jailName is a hook for tests.
var jailName = bsdproc.JailName

// attestPlatform answers for a caller in another jail than the agent.  A
// caller in the agent's own jail is attested as upstream does (done is
// false).  For any other caller, "refuse" (the default) denies the request,
// and "qualify" returns only jail-qualified selectors: unix:jail:<name>,
// unix:jail_uid:<name>:<uid> and unix:jail_gid:<name>:<gid>, never the
// plain uid, gid, group, path or sha256 selectors that a host entry names.
// The name is the jail's name as the agent sees it (jail_get(2)).
//
// Only the process info this file creates carries a jail; processInfo test
// doubles of upstream's suite are attested as upstream does.
func attestPlatform(proc processInfo, config *Configuration) (selectorValues []string, done bool, err error) {
	ps, ok := proc.(freebsdProcessInfo)
	if !ok {
		return nil, false, nil
	}
	own, err := agentJail()
	if err != nil {
		return nil, false, status.Errorf(codes.Internal, "agent jail lookup: %v", err)
	}
	jid := ps.kp.Jid
	if jid == own {
		return nil, false, nil
	}
	switch config.JailedCallers {
	case "", jailedCallersRefuse:
		return nil, false, status.Errorf(codes.PermissionDenied,
			"caller runs in jail %d, not in the agent's own jail (jailed_callers = %q)", jid, jailedCallersRefuse)
	case jailedCallersQualify:
		name, err := jailName(jid)
		if err != nil {
			return nil, false, status.Errorf(codes.Internal, "jail name lookup: %v", err)
		}
		if ps.kp.Ngroups < 1 {
			return nil, false, status.Error(codes.Internal, "GIDs lookup: no GIDs for process")
		}
		return []string{
			makeSelectorValue("jail", name),
			makeSelectorValue("jail_uid", fmt.Sprintf("%s:%d", name, ps.kp.Uid)),
			makeSelectorValue("jail_gid", fmt.Sprintf("%s:%d", name, ps.kp.Groups[0])),
		}, true, nil
	default:
		return nil, false, status.Errorf(codes.Internal, "invalid jailed_callers %q", config.JailedCallers)
	}
}

// checkPlatformConfig refuses what cannot be honored on FreeBSD.
func checkPlatformConfig(config *Configuration) error {
	if os.Getenv("HOST_PROC") != "" {
		return errors.New("HOST_PROC is not supported on FreeBSD: processes are read with sysctl kern.proc, in the agent's own jail")
	}
	switch config.JailedCallers {
	case "", jailedCallersRefuse, jailedCallersQualify:
	default:
		return fmt.Errorf("jailed_callers must be %q or %q, not %q", jailedCallersRefuse, jailedCallersQualify, config.JailedCallers)
	}
	return nil
}
