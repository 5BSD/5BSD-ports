--- server/sandbox_network.go.orig
+++ server/sandbox_network.go
@@ -6,6 +6,7 @@
 	"math"
 	"os"
 	"path/filepath"
+	"runtime"
 	"strings"
 	"time"
 
@@ -325,6 +326,18 @@
 		podAnnotations = make(map[string]string)
 	}
 
+	// FreeBSD delegates host ports to the CNI portmap plugin. Linux keeps
+	// using CRI-O's internal hostport manager; do not program ports twice.
+	var portMappings []ocicni.PortMapping
+	if runtime.GOOS == "freebsd" {
+		for _, mapping := range sb.PortMappings() {
+			portMappings = append(portMappings, ocicni.PortMapping{
+				HostPort: mapping.HostPort, ContainerPort: mapping.ContainerPort,
+				Protocol: strings.ToLower(string(mapping.Protocol)), HostIP: mapping.HostIP,
+			})
+		}
+	}
+
 	return ocicni.PodNetwork{
 		Name:      sb.KubeName(),
 		Namespace: sb.Namespace(),
@@ -334,6 +347,7 @@
 		NetNS:     sb.NetNsPath(),
 		RuntimeConfig: map[string]ocicni.RuntimeConfig{
 			network: {
+				PortMappings:   portMappings,
 				Bandwidth:      bwConfig,
 				CgroupPath:     sb.CgroupParent(),
 				PodAnnotations: &podAnnotations,
