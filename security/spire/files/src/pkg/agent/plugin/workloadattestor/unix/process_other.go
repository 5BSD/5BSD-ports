//go:build !windows && !freebsd

package unix

import (
	"errors"

	"github.com/shirou/gopsutil/v4/process"
)

func newProcessInfo(pid int32) (processInfo, error) {
	p, err := process.NewProcess(pid)
	return PSProcessInfo{p}, err
}

func attestPlatform(processInfo, *Configuration) ([]string, bool, error) {
	return nil, false, nil
}

func checkPlatformConfig(config *Configuration) error {
	if config.JailedCallers != "" {
		return errors.New("jailed_callers is supported on FreeBSD only")
	}
	return nil
}
