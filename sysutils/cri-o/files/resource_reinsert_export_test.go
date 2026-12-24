package server

import (
	"context"
	"github.com/cri-o/cri-o/internal/oci"
	specs "github.com/opencontainers/runtime-spec/specs-go"
)

func (s *Server) UpdateContainerResourceStateForIdentityTest(ctx context.Context, c *oci.Container, r *specs.LinuxResources) error {
	return s.updateContainerResourceState(ctx, c, r)
}
