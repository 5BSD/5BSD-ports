--- /dev/null
+++ plugins/ipam/host-local/backend/disk/match_lease_test.go
@@ -0,0 +1,95 @@
+package disk
+
+import (
+	"errors"
+	"math/rand"
+	"net"
+	"os"
+	"path/filepath"
+	"strings"
+	"testing"
+)
+
+func TestLeaseStreamingMatchesTrimSpace(t *testing.T) {
+	d := t.TempDir()
+	p := filepath.Join(d, "lease")
+	random := rand.New(rand.NewSource(13))
+	cases := []string{"", "  \t\n", "  owner\r\neth0 \n", "\u2003owner\u2003", string([]byte{0xff, 'x', 0xfe}), strings.Repeat("x", 2<<20)}
+	for i := 0; i < 100; i++ {
+		b := make([]byte, random.Intn(100))
+		_, _ = random.Read(b)
+		cases = append(cases, string(b))
+	}
+	targets := []string{"", "owner", "owner\r\neth0", " x ", "\u2003owner\u2003", string([]byte{0xff, 'x', 0xfe}), strings.Repeat("x", 2<<20)}
+	cases = append(cases, strings.Repeat("a", 4095)+"\u2003"+strings.Repeat("b", 4100), "\u2003"+strings.Repeat("c", 8193)+"\u2003", strings.Repeat("a", 4095)+string([]byte{0xff})+strings.Repeat("b", 4100))
+	for _, data := range cases {
+		targets = append(targets, strings.TrimSpace(data))
+	}
+	for _, data := range cases {
+		if err := os.WriteFile(p, []byte(data), 0600); err != nil {
+			t.Fatal(err)
+		}
+		got, err := matchLeaseFile(p, targets)
+		if err != nil {
+			t.Fatal(err)
+		}
+		for i, target := range targets {
+			want := strings.TrimSpace(data) == target
+			if got[i] != want {
+				t.Fatalf("data=%q target=%q got=%v want=%v", data, target, got[i], want)
+			}
+		}
+	}
+}
+func TestLeaseStreamingLongOwnerLifecycle(t *testing.T) {
+	s, e := New("network", t.TempDir())
+	if e != nil {
+		t.Fatal(e)
+	}
+	defer s.Close()
+	id := strings.Repeat("x", (1<<20)+73)
+	ip := net.ParseIP("192.0.2.55")
+	if e = s.Lock(); e != nil {
+		t.Fatal(e)
+	}
+	ok, e := s.Reserve(id, "eth0", ip, "0")
+	_ = s.Unlock()
+	if e != nil || !ok {
+		t.Fatal(ok, e)
+	}
+	found, e := s.FindByID(id, "eth0")
+	if e != nil || !found {
+		t.Fatalf("find=%v err=%v", found, e)
+	}
+	ips, e := s.GetByID(id, "eth0")
+	if e != nil || len(ips) != 1 || !ips[0].Equal(ip) {
+		t.Fatalf("ips=%v err=%v", ips, e)
+	}
+	if e = s.Lock(); e != nil {
+		t.Fatal(e)
+	}
+	e = s.ReleaseByID(id, "eth0")
+	_ = s.Unlock()
+	if e != nil {
+		t.Fatal(e)
+	}
+	if _, e = os.Stat(filepath.Join(s.dataDir, ip.String())); !os.IsNotExist(e) {
+		t.Fatalf("lease retained: %v", e)
+	}
+}
+
+type leaseFailReader struct{ sent bool }
+
+func (r *leaseFailReader) Read(p []byte) (int, error) {
+	if !r.sent {
+		r.sent = true
+		return copy(p, []byte("nonmatching")), nil
+	}
+	return 0, errors.New("injected read error")
+}
+func TestLeaseStreamingMismatchStillReportsReadError(t *testing.T) {
+	_, err := matchLeaseReader(&leaseFailReader{}, []string{"owner"})
+	if err == nil {
+		t.Fatal("read error swallowed after mismatch")
+	}
+}
