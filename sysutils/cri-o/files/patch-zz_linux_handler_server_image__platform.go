--- /dev/null
+++ server/image_platform.go
@@ -0,0 +1,119 @@
+package server
+
+import (
+	"context"
+	"encoding/json"
+	"fmt"
+	"github.com/cri-o/cri-o/internal/annotations"
+	"github.com/cri-o/cri-o/internal/lib/sandbox"
+	"github.com/cri-o/cri-o/internal/oci"
+	storage "github.com/cri-o/cri-o/internal/storage"
+	"github.com/opencontainers/runtime-tools/generate"
+	imageTypes "go.podman.io/image/v5/types"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"runtime"
+)
+
+const imagePolicyReceipt = sandbox.ImagePolicyReceiptAnnotation
+
+func imagePlatformContext(base *imageTypes.SystemContext, required string) *imageTypes.SystemContext {
+	result := imageTypes.SystemContext{}
+	if base != nil {
+		result = *base
+	}
+	if required != "" {
+		result.OSChoice = required
+		result.ArchitectureChoice = runtime.GOARCH
+		result.VariantChoice = ""
+	}
+	return &result
+}
+func verifyRequiredImage(required string, image *storage.ImageResult) error {
+	if required == "" {
+		return nil
+	}
+	if image == nil || image.OCIConfig == nil {
+		return fmt.Errorf("required image platform has no OCI configuration")
+	}
+	if image.OCIConfig.OS != required || image.OCIConfig.Architecture != runtime.GOARCH {
+		return fmt.Errorf("image platform %s/%s does not satisfy required %s/%s", image.OCIConfig.OS, image.OCIConfig.Architecture, required, runtime.GOARCH)
+	}
+	return nil
+}
+func (s *Server) sandboxImagePolicy(sb *sandbox.Sandbox) (string, error) {
+	if sb == nil {
+		return "", fmt.Errorf("sandbox is unavailable")
+	}
+	return s.validateSandboxImageReceipt(sb.RuntimeHandler(), sb.ImagePolicyReceipt())
+}
+
+func (s *Server) validateSandboxImageReceipt(handler, persistedReceipt string) (string, error) {
+	required, receipt, err := s.config.RequiredImagePolicy(handler)
+	if err != nil {
+		return "", err
+	}
+	if persistedReceipt != receipt {
+		return "", fmt.Errorf("sandbox image policy changed or has no persisted receipt; recreate sandbox")
+	}
+	return required, nil
+}
+func (s *Server) bindSandboxImagePolicy(req *types.RunPodSandboxRequest) (*types.RunPodSandboxRequest, error) {
+	if req == nil || req.Config == nil {
+		return nil, fmt.Errorf("sandbox config required")
+	}
+	// The sandbox writer later copies arbitrary annotations and labels into
+	// the OCI spec. Reject aliases that could replace persisted authority.
+	for _, values := range []map[string]string{req.Config.Annotations, req.Config.Labels} {
+		for _, key := range []string{imagePolicyReceipt, annotations.Annotations, annotations.RuntimeHandler} {
+			if _, exists := values[key]; exists {
+				return nil, fmt.Errorf("reserved sandbox image policy metadata %q cannot be supplied by caller", key)
+			}
+		}
+	}
+	_, _, err := s.config.RequiredImagePolicy(req.RuntimeHandler)
+	if err != nil {
+		return nil, err
+	}
+	// Metadata must remain exactly the caller's metadata in all CRI responses.
+	return req, nil
+}
+func (s *Server) verifyContainerImagePolicy(ctx context.Context, c *oci.Container) error {
+	required, err := s.sandboxImagePolicy(s.getSandbox(ctx, c.Sandbox()))
+	if err != nil {
+		return err
+	}
+	if required == "" {
+		return nil
+	}
+	if c.Restore() {
+		return fmt.Errorf("checkpoint restore unsupported for required image platform")
+	}
+	id := c.ImageID()
+	if id == nil {
+		return fmt.Errorf("required image platform needs persisted image ID")
+	}
+	image, err := s.ContainerServer.StorageImageServer().ImageStatusByID(imagePlatformContext(s.config.SystemContext, required), *id)
+	if err != nil {
+		return err
+	}
+	return verifyRequiredImage(required, image)
+}
+
+// writeSandboxImagePolicy is shared by the actual sandbox spec writer and its
+// save/load test. The infrastructure image itself remains native-capable.
+func (s *Server) writeSandboxImagePolicy(g *generate.Generator, values map[string]string, handler string) error {
+	_, receipt, err := s.config.RequiredImagePolicy(handler)
+	if err != nil {
+		return err
+	}
+	data, err := json.Marshal(values)
+	if err != nil {
+		return err
+	}
+	g.AddAnnotation(annotations.Annotations, string(data))
+	g.AddAnnotation(annotations.RuntimeHandler, handler)
+	if receipt != "" {
+		g.AddAnnotation(imagePolicyReceipt, receipt)
+	}
+	return nil
+}
