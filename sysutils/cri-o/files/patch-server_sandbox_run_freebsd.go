--- server/sandbox_run_freebsd.go.orig
+++ server/sandbox_run_freebsd.go
@@ -11,8 +11,6 @@
 
 	cnitypes "github.com/containernetworking/cni/pkg/types"
 	current "github.com/containernetworking/cni/pkg/types/100"
-	"go.podman.io/storage"
-	"go.podman.io/storage/pkg/idtools"
 	"github.com/cri-o/cri-o/internal/annotations"
 	"github.com/cri-o/cri-o/internal/config/node"
 	"github.com/cri-o/cri-o/internal/config/nsmgr"
@@ -28,6 +26,8 @@
 	json "github.com/goccy/go-json"
 	"github.com/opencontainers/runtime-tools/generate"
 	"github.com/sirupsen/logrus"
+	"go.podman.io/storage"
+	"go.podman.io/storage/pkg/idtools"
 	types "k8s.io/cri-api/pkg/apis/runtime/v1"
 	kubeletTypes "k8s.io/kubelet/pkg/types"
 )
@@ -42,1 +42,4 @@
+	if err := validatePlatformSandboxSecurityContext(req.GetConfig()); err != nil {
+		return nil, err
+	}
 	sbox := libsandbox.NewBuilder()
@@ -523,7 +523,7 @@
 		}
 
 		// Now that we've succeeded in stopping the network, cleanup namespaces
-		log.Infof(ctx, nsCleanupDescription)
+		log.Infof(ctx, "%s", nsCleanupDescription)
 		return nsCleanupFunc()
 	})
 	if result != nil {
