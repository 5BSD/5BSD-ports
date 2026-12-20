//go:build freebsd

package unix

import (
	"errors"
	"os"
	"strconv"

	"github.com/shirou/gopsutil/v4/process"
)

// freebsdProcessInfo reads the process through sysctl(3) kern.proc
// (gopsutil): the effective UID and GID and the groups from kinfo_proc, the
// path from KERN_PROC_PATHNAME. The peer tracker's IsAlive check, made
// after attestation, requires the UID and groups to equal the ones the
// kernel recorded with LOCAL_PEERCRED when the workload connected.
type freebsdProcessInfo struct {
	PSProcessInfo
}

func newProcessInfo(pid int32) (processInfo, error) {
	p, err := process.NewProcess(pid)
	if err != nil {
		return nil, err
	}
	return freebsdProcessInfo{PSProcessInfo{p}}, nil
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

// checkPlatformConfig refuses what cannot be honored on FreeBSD.
func checkPlatformConfig(*Configuration) error {
	if os.Getenv("HOST_PROC") != "" {
		return errors.New("HOST_PROC is not supported on FreeBSD: processes are read with sysctl kern.proc, in the agent's own jail")
	}
	return nil
}
