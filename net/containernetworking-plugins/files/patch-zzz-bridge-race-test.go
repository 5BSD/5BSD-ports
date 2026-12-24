--- plugins/freebsd/main/bridge/bridge_race_test.go.orig
+++ plugins/freebsd/main/bridge/bridge_race_test.go
@@ -0,0 +1,123 @@
+package main
+
+import (
+	"errors"
+	"net"
+	"sync"
+	"testing"
+)
+
+func TestConcurrentBridgeCreation(t *testing.T) {
+	var mu sync.Mutex
+	created := false
+	create := func() error {
+		mu.Lock()
+		defer mu.Unlock()
+		if created {
+			return errors.New("already exists")
+		}
+		created = true
+		return nil
+	}
+	lookup := func(name string) (*net.Interface, error) { return &net.Interface{Name: name}, nil }
+	group := func(*net.Interface) error { return nil }
+	start := make(chan struct{})
+	errs := make(chan error, 2)
+	for i := 0; i < 2; i++ {
+		go func() { <-start; errs <- createBridge("cni-match", create, lookup, group) }()
+	}
+	close(start)
+	for i := 0; i < 2; i++ {
+		if err := <-errs; err != nil {
+			t.Fatal(err)
+		}
+	}
+}
+
+func TestCreateBridgeFailureRemainsFailure(t *testing.T) {
+	create := func() error { return errors.New("create denied") }
+	tests := []struct {
+		name   string
+		lookup func(string) (*net.Interface, error)
+		group  func(*net.Interface) error
+	}{
+		{"lookup failure", func(string) (*net.Interface, error) { return nil, errors.New("not found") }, nil},
+		{"wrong name", func(string) (*net.Interface, error) { return &net.Interface{Name: "other"}, nil }, nil},
+		{"not a bridge", func(s string) (*net.Interface, error) { return &net.Interface{Name: s}, nil }, func(*net.Interface) error { return errors.New("not a bridge") }},
+		{"group error", func(s string) (*net.Interface, error) { return &net.Interface{Name: s}, nil }, func(*net.Interface) error { return errors.New("failed") }},
+	}
+	for _, tc := range tests {
+		t.Run(tc.name, func(t *testing.T) {
+			if createBridge("cni-match", create, tc.lookup, tc.group) == nil {
+				t.Fatal("accepted failed create")
+			}
+		})
+	}
+}
+
+func TestConcurrentGatewayCreation(t *testing.T) {
+	_, wanted, err := net.ParseCIDR("10.245.1.1/24")
+	if err != nil {
+		t.Fatal(err)
+	}
+	wanted.IP = net.ParseIP("10.245.1.1")
+	var mu sync.Mutex
+	created := false
+	add := func() error {
+		mu.Lock()
+		defer mu.Unlock()
+		if created {
+			return errors.New("already exists")
+		}
+		created = true
+		return nil
+	}
+	addresses := func() ([]net.Addr, error) {
+		mu.Lock()
+		defer mu.Unlock()
+		if created {
+			return []net.Addr{wanted}, nil
+		}
+		return nil, nil
+	}
+	start := make(chan struct{})
+	errs := make(chan error, 2)
+	for i := 0; i < 2; i++ {
+		go func() { <-start; errs <- addAddrOrVerify(wanted, add, addresses) }()
+	}
+	close(start)
+	for i := 0; i < 2; i++ {
+		if err := <-errs; err != nil {
+			t.Fatal(err)
+		}
+	}
+}
+
+func TestFailedGatewayAddIsNotMasked(t *testing.T) {
+	_, wanted, _ := net.ParseCIDR("10.245.1.1/24")
+	wanted.IP = net.ParseIP("10.245.1.1")
+	_, different, _ := net.ParseCIDR("10.245.1.1/25")
+	different.IP = net.ParseIP("10.245.1.1")
+	add := func() error { return errors.New("add denied") }
+	for name, lookup := range map[string]func() ([]net.Addr, error){
+		"missing":       func() ([]net.Addr, error) { return nil, nil },
+		"wrong prefix":  func() ([]net.Addr, error) { return []net.Addr{different}, nil },
+		"lookup failed": func() ([]net.Addr, error) { return nil, errors.New("lookup failed") },
+	} {
+		t.Run(name, func(t *testing.T) {
+			if addAddrOrVerify(wanted, add, lookup) == nil {
+				t.Fatal("failed add accepted")
+			}
+		})
+	}
+}
+
+func TestKernelBridgeTypeRejectsLoopback(t *testing.T) {
+	iface, err := net.InterfaceByName("lo0")
+	if err != nil {
+		t.Skipf("loopback unavailable: %v", err)
+	}
+	if err := verifyBridgeType(iface); err == nil {
+		t.Fatal("kernel loopback reported as a bridge")
+	}
+}
