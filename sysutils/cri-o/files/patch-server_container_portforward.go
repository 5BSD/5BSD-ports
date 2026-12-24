--- server/container_portforward.go.orig
+++ server/container_portforward.go
@@ -10,6 +10,7 @@
 	types "k8s.io/cri-api/pkg/apis/runtime/v1"
 
 	"github.com/cri-o/cri-o/internal/log"
+	"github.com/cri-o/cri-o/internal/oci"
 )
 
 // PortForward prepares a streaming endpoint to forward ports from a PodSandbox.
@@ -55,7 +56,7 @@
 		return fmt.Errorf("sandbox %s is not running", podSandboxID)
 	}
 
-	netNsPath := sb.NetNsPath()
+	netNsPath := oci.PortForwardNamespace(sb.NetNsPath(), sb.HostNetwork())
 	if netNsPath == "" {
 		return fmt.Errorf(
 			"network namespace path of sandbox %s is empty", sb.ID(),
