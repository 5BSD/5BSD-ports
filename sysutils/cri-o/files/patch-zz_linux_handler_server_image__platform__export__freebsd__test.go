--- /dev/null
+++ server/image_platform_export_freebsd_test.go
@@ -0,0 +1,38 @@
+package server
+
+import (
+	"context"
+	"github.com/cri-o/cri-o/internal/factory/container"
+	"github.com/cri-o/cri-o/internal/lib/sandbox"
+	"github.com/cri-o/cri-o/internal/storage"
+	"github.com/opencontainers/runtime-tools/generate"
+	imageTypes "go.podman.io/image/v5/types"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// Test-only exports invoke production paths; they do not replace dependencies.
+func (s *Server) BindImagePolicyForTest(r *types.RunPodSandboxRequest) (*types.RunPodSandboxRequest, error) {
+	return s.bindSandboxImagePolicy(r)
+}
+func (s *Server) WriteImagePolicyForTest(g *generate.Generator, a map[string]string, h string) error {
+	return s.writeSandboxImagePolicy(g, a, h)
+}
+func (s *Server) CheckSandboxImagePolicyForTest(sb *sandbox.Sandbox) error {
+	_, err := s.sandboxImagePolicy(sb)
+	return err
+}
+func (s *Server) ResolveImagePolicyForTest(ctx context.Context, config *types.ContainerConfig, pod *types.PodSandboxConfig, sb *sandbox.Sandbox) error {
+	c, err := container.New()
+	if err != nil {
+		return err
+	}
+	if err = c.SetConfig(config, pod); err != nil {
+		return err
+	}
+	_, err = s.resolveAndVerifyContainerImage(ctx, c, sb)
+	return err
+}
+
+func (s *Server) PullCandidatePolicyForTest(ctx context.Context, source *imageTypes.SystemContext, candidate storage.RegistryImageReference, required string) (storage.RegistryImageReference, error) {
+	return s.pullImageCandidate(ctx, source, candidate, nil, "", required)
+}
