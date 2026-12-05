--- plugins/freebsd/main/bridge/pf_preflight_test.go
+++ plugins/freebsd/main/bridge/pf_preflight_test.go
@@ -4,6 +4,7 @@
 	"errors"
 	"github.com/containernetworking/cni/pkg/skel"
 	current "github.com/containernetworking/cni/pkg/types/100"
+	gojail "github.com/gizahNL/gojail"
 	"net"
 	"os"
 	"syscall"
@@ -31,6 +32,9 @@
 }
 
 func TestIPMasqPFPreflightOnlyWhenRequested(t *testing.T) {
+	oldJail := addFindJail
+	defer func() { addFindJail = oldJail }()
+	addFindJail = func(string) (gojail.Jail, error) { return nil, nil }
 	oldStat, oldBridge := addStatPF, addSetupBridge
 	defer func() { addStatPF, addSetupBridge = oldStat, oldBridge }()
 	sentinel := errors.New("bridge sentinel")
