package server

import (
	"context"
	"github.com/cri-o/cri-o/internal/oci"
	"github.com/cri-o/cri-o/internal/storage"
	v1 "github.com/opencontainers/image-spec/specs-go/v1"
	"github.com/opencontainers/runtime-tools/generate"
	types "k8s.io/cri-api/pkg/apis/runtime/v1"
)

func (s *Server) SetupImageEnvForTest(g *generate.Generator, img *v1.Image, config *types.ContainerConfig, root string) error {
	_, err := s.setupContainerEnvironmentAndWorkdir(context.Background(), g, config, img, &storage.ContainerInfo{Config: img}, root, "", nil, nil)
	return err
}

func ReapplySharedCPUsForEnvTest(c *oci.Container, r *types.UpdateContainerResourcesRequest) error {
	return reapplySharedCPUs(c, r)
}
