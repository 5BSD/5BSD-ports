//go:build linux && test

package server

import (
	nriapi "github.com/containerd/nri/pkg/api"
	types "k8s.io/cri-api/pkg/apis/runtime/v1"
	"testing"
)

func TestLinuxPlatformGuardsPreserveResourceInputs(t *testing.T) {
	r := &types.LinuxContainerResources{MemoryLimitInBytes: 1024, CpuQuota: 50000, CpuPeriod: 100000, CpuShares: 512}
	if err := validatePlatformResourceCreate(r); err != nil {
		t.Fatal(err)
	}
	if r.MemoryLimitInBytes != 1024 || r.CpuQuota != 50000 || r.CpuPeriod != 100000 || r.CpuShares != 512 {
		t.Fatal("CRI resources mutated")
	}
	if err := validatePlatformPIDLimit("linux", 42); err != nil {
		t.Fatal(err)
	}
	if err := validatePlatformPIDLimit("freebsd", 42); err == nil {
		t.Fatal("FreeBSD PID policy missing")
	}
	if err := validatePlatformPIDLimit("freebsd", -1); err != nil {
		t.Fatal(err)
	}
	n := &nriapi.LinuxResources{Memory: &nriapi.LinuxMemory{Limit: &nriapi.OptionalInt64{Value: 1024}}, Pids: &nriapi.LinuxPids{Limit: 42}}
	if err := validateFreeBSDNRIResources(n); err != nil {
		t.Fatal(err)
	}
	if n.Memory.Limit.Value != 1024 || n.Pids.Limit != 42 {
		t.Fatal("NRI resources mutated")
	}
	if err := validateFreeBSDNRIAdjustment(nil); err != nil {
		t.Fatal(err)
	}
}
