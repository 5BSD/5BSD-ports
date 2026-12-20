//go:build !windows && !freebsd

package unix

import "github.com/shirou/gopsutil/v4/process"

func newProcessInfo(pid int32) (processInfo, error) {
	p, err := process.NewProcess(pid)
	return PSProcessInfo{p}, err
}

func checkPlatformConfig(*Configuration) error {
	return nil
}
