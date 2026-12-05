--- plugins/freebsd/main/bridge/ifname_preflight_test.go
+++ plugins/freebsd/main/bridge/ifname_preflight_test.go
@@ -4,6 +4,7 @@
 	"fmt"
 	"github.com/containernetworking/cni/pkg/skel"
 	current "github.com/containernetworking/cni/pkg/types/100"
+	gojail "github.com/gizahNL/gojail"
 	"golang.org/x/sys/unix"
 	"net"
 	"strings"
@@ -29,6 +30,9 @@
 }
 
 func TestValidIfnameReachesBridge(t *testing.T) {
+	oldJail := addFindJail
+	defer func() { addFindJail = oldJail }()
+	addFindJail = func(string) (gojail.Jail, error) { return nil, nil }
 	old := addSetupBridge
 	defer func() { addSetupBridge = old }()
 	called := false
