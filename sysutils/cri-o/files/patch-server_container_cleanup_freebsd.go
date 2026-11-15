--- /dev/null
+++ server/container_cleanup_freebsd.go
@@ -0,0 +1,35 @@
+package server
+
+import (
+	"context"
+	"fmt"
+	"github.com/cri-o/cri-o/internal/lib/sandbox"
+	"github.com/cri-o/cri-o/internal/oci"
+)
+
+// FreeBSD nullfs mounts keep their backing volume mounted even after every
+// container process exits. Release the stopped OCI task before kubelet tears
+// down pod volumes; retain CRI metadata, logs and the image layer for inspection.
+func (s *Server) cleanupStoppedPlatformTask(ctx context.Context, ctr *oci.Container, sb *sandbox.Sandbox) error {
+	// A sandbox jail may still contain other live containers after its pause
+	// process exits. Sandbox lifecycle owns that jail, never this per-task path.
+	if ctr.Spoofed() || sb == nil || sb.InfraContainer() == nil || ctr.ID() == sb.InfraContainer().ID() {
+		return nil
+	}
+	if err := s.ContainerServer.Runtime().UpdateContainerStatus(ctx, ctr); err != nil {
+		return fmt.Errorf("refresh stopped task: %w", err)
+	}
+	state := ctr.State()
+	if state.Status != oci.ContainerStateStopped || state.ExitCode == nil || state.Finished.IsZero() {
+		return fmt.Errorf("refusing task cleanup before terminal status is known")
+	}
+	// Persist before deleting OCI state, so a daemon crash cannot turn a known
+	// exit code into an unknown-runtime-state error on restore.
+	if err := s.ContainerStateToDisk(ctx, ctr); err != nil {
+		return fmt.Errorf("persist stopped task: %w", err)
+	}
+	if err := s.ContainerServer.Runtime().DeleteContainer(ctx, ctr); err != nil {
+		return fmt.Errorf("release stopped OCI task: %w", err)
+	}
+	return nil
+}
