package server

import (
	"fmt"
	nriapi "github.com/containerd/nri/pkg/api"
	types "k8s.io/cri-api/pkg/apis/runtime/v1"
)

// These restrictions describe FreeBSD runtime limitations only. Linux
// retains its existing CRI and NRI resource validation and handling.
func validatePlatformResourceCreate(*types.LinuxContainerResources) error { return nil }
func validatePlatformPIDLimit(goos string, limit int64) error {
	if goos == "freebsd" && limit != -1 {
		return fmt.Errorf("FreeBSD container PID limit %d cannot be enforced", limit)
	}
	return nil
}
func validateFreeBSDNRIAdjustment(*nriapi.ContainerAdjustment) error { return nil }
func validateFreeBSDNRIResources(*nriapi.LinuxResources) error       { return nil }
