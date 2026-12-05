--- plugins/freebsd/main/bridge/bridge.go
+++ plugins/freebsd/main/bridge/bridge.go
@@ -23,9 +23,11 @@
 	"os"
 	"os/exec"
 	"strconv"
+	"strings"
 	"syscall"
 
 	"github.com/gizahNL/gojail"
+	"golang.org/x/sys/unix"
 
 	"github.com/containernetworking/cni/pkg/skel"
 	"github.com/containernetworking/cni/pkg/types"
@@ -521,6 +523,10 @@
 
 	if err := validateUnsupportedOptions(args.StdinData, n); err != nil {
 		return err
+	}
+
+	if args.IfName == "" || len(args.IfName) >= unix.IFNAMSIZ || strings.IndexByte(args.IfName, 0) >= 0 {
+		return fmt.Errorf("invalid container interface name %q", args.IfName)
 	}
 
 	if n.IPMasq {
