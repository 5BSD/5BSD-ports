--- plugins/freebsd/main/bridge/bridge_guest_race_test.go.orig
+++ plugins/freebsd/main/bridge/bridge_guest_race_test.go
@@ -0,0 +1,111 @@
+package main
+
+import (
+	"fmt"
+	"net"
+	"os"
+	"os/exec"
+	"regexp"
+	"sync"
+	"sync/atomic"
+	"testing"
+)
+
+// Opt-in disposable VM test: creates and deletes only its named bridge.
+func TestGuestConcurrentBridgeAndGateway(t *testing.T) {
+	name := os.Getenv("CNI_RACE_BRIDGE")
+	if name == "" {
+		t.Skip("explicit disposable guest test not requested")
+	}
+	if os.Geteuid() != 0 || !regexp.MustCompile(`^cnirace[0-9a-f]{6}$`).MatchString(name) {
+		t.Fatal("root and unique bridge name required")
+	}
+	if st, err := os.Lstat("/tests/5bsd-cloud-disposable"); err != nil || !st.Mode().IsRegular() {
+		t.Fatal("disposable marker required")
+	}
+	if _, err := net.InterfaceByName(name); err == nil {
+		t.Fatal("bridge name already exists")
+	}
+	var won atomic.Int32
+	var createFailures atomic.Int32
+	var ownedIndex atomic.Int32
+	create := func() error {
+		err := exec.Command("ifconfig", "bridge", "create", "name", name).Run()
+		if err != nil {
+			createFailures.Add(1)
+			return err
+		}
+		iface, err := net.InterfaceByName(name)
+		if err != nil {
+			return err
+		}
+		ownedIndex.Store(int32(iface.Index))
+		won.Add(1)
+		return nil
+	}
+	defer func() {
+		idx := ownedIndex.Load()
+		if idx == 0 {
+			return
+		}
+		iface, err := net.InterfaceByName(name)
+		if err != nil || int32(iface.Index) != idx || verifyBridgeType(iface) != nil {
+			t.Error("owned bridge identity changed; retained for inspection")
+			return
+		}
+		if out, err := exec.Command("ifconfig", name, "destroy").CombinedOutput(); err != nil {
+			t.Errorf("bridge cleanup: %v: %s", err, out)
+		}
+	}()
+	runBoth := func(fn func() error) []error {
+		var wg sync.WaitGroup
+		start := make(chan struct{})
+		errs := make([]error, 2)
+		for i := range errs {
+			wg.Add(1)
+			go func(i int) { defer wg.Done(); <-start; errs[i] = fn() }(i)
+		}
+		close(start)
+		wg.Wait()
+		return errs
+	}
+	for _, err := range runBoth(func() error { return createBridge(name, create, net.InterfaceByName, verifyBridgeType) }) {
+		if err != nil {
+			t.Errorf("concurrent create: %v", err)
+		}
+	}
+	if t.Failed() {
+		return
+	}
+	if won.Load() != 1 || createFailures.Load() != 1 {
+		t.Fatalf("expected one create and one collision, got %d/%d", won.Load(), createFailures.Load())
+	}
+	iface, err := net.InterfaceByName(name)
+	if err != nil {
+		t.Fatal(err)
+	}
+	_, addr, err := net.ParseCIDR("198.18.77.1/24")
+	if err != nil {
+		t.Fatal(err)
+	}
+	addr.IP = net.ParseIP("198.18.77.1")
+	for _, err := range runBoth(func() error { return addAddrOrVerify(addr, func() error { return addAddr(iface, addr) }, iface.Addrs) }) {
+		if err != nil {
+			t.Errorf("concurrent alias: %v", err)
+		}
+	}
+	addrs, err := iface.Addrs()
+	if err != nil {
+		t.Fatal(err)
+	}
+	found := false
+	for _, a := range addrs {
+		if a.String() == addr.String() {
+			found = true
+		}
+	}
+	if !found {
+		t.Fatal("gateway absent")
+	}
+	fmt.Printf("GUEST_BRIDGE_RACE_PASS bridge=%s index=%d addr=%s creates=%d collisions=%d\n", name, iface.Index, addr, won.Load(), createFailures.Load())
+}
