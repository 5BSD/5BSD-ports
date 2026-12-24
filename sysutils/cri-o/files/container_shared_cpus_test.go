package server

import (
	"testing"

	"github.com/cri-o/cri-o/internal/oci"
	specs "github.com/opencontainers/runtime-spec/specs-go"
	types "k8s.io/cri-api/pkg/apis/runtime/v1"
)

func TestReapplySharedCPUsMalformedEnvironment(t *testing.T) {
	cases := []struct {
		name       string
		env        []string
		cpus, want string
		wantErr    bool
	}{
		{"bare key", []string{"OPENSHIFT_SHARED_CPUS"}, "1", "1", false},
		{"valid value", []string{"OPENSHIFT_SHARED_CPUS=2-3"}, "1", "1-3", false},
		{"extra equals preserves existing behavior", []string{"OPENSHIFT_SHARED_CPUS=2=3"}, "1", "1-2", false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			ctr := &oci.Container{}
			ctr.SetSpec(&specs.Spec{Process: &specs.Process{Env: tc.env}})
			req := &types.UpdateContainerResourcesRequest{Linux: &types.LinuxContainerResources{CpusetCpus: tc.cpus}}
			err := reapplySharedCPUs(ctr, req)
			if (err != nil) != tc.wantErr {
				t.Fatalf("error = %v; want error %v", err, tc.wantErr)
			}
			if req.Linux.CpusetCpus != tc.want {
				t.Fatalf("cpus = %q; want %q", req.Linux.CpusetCpus, tc.want)
			}
		})
	}
}
