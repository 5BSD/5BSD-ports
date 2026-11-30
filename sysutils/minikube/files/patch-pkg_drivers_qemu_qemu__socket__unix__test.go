--- /dev/null
+++ pkg/drivers/qemu/qemu_socket_unix_test.go
@@ -0,0 +1,115 @@
+//go:build freebsd || linux || darwin
+
+package qemu
+
+import (
+	"encoding/json"
+	"fmt"
+	"net"
+	"os"
+	"path/filepath"
+	"strconv"
+	"testing"
+	"time"
+
+	"github.com/docker/machine/libmachine/state"
+)
+
+// TestGetStateQMPUnix exercises the actual pidfile, process probe, QMP handshake,
+// query and state mapping with a local protocol peer, without launching QEMU.
+func TestGetStateQMPUnix(t *testing.T) {
+	for _, tc := range []struct {
+		status string
+		want   state.State
+	}{
+		{"running", state.Running}, {"paused", state.Paused},
+		{"shutdown", state.Stopped}, {"guest-panicked", state.None},
+	} {
+		t.Run(tc.status, func(t *testing.T) {
+			// Keep the socket path short enough for sockaddr_un on supported systems.
+			root, err := os.MkdirTemp("/tmp", "mq-")
+			if err != nil {
+				t.Fatal(err)
+			}
+			t.Cleanup(func() { os.RemoveAll(root) })
+			d := NewDriver("vm", root).(*Driver)
+			if err := os.MkdirAll(filepath.Dir(d.pidfilePath()), 0700); err != nil {
+				t.Fatal(err)
+			}
+			if err := os.WriteFile(d.pidfilePath(), []byte(strconv.Itoa(os.Getpid())), 0600); err != nil {
+				t.Fatal(err)
+			}
+			l, err := net.ListenUnix("unix", &net.UnixAddr{Name: d.monitorPath(), Net: "unix"})
+			if err != nil {
+				t.Fatal(err)
+			}
+			t.Cleanup(func() { l.Close() })
+			if err := l.SetDeadline(time.Now().Add(5 * time.Second)); err != nil {
+				t.Fatal(err)
+			}
+			served := make(chan error, 1)
+			go func() {
+				c, err := l.AcceptUnix()
+				if err != nil {
+					served <- err
+					return
+				}
+				defer c.Close()
+				if err := c.SetDeadline(time.Now().Add(5 * time.Second)); err != nil {
+					served <- err
+					return
+				}
+				if _, err := fmt.Fprintln(c, `{"QMP":{"version":{"qemu":{"major":9,"minor":0,"micro":0},"package":""},"capabilities":[]}}`); err != nil {
+					served <- err
+					return
+				}
+				dec := json.NewDecoder(c)
+				for _, command := range []string{"qmp_capabilities", "query-status"} {
+					var req struct {
+						Execute string `json:"execute"`
+					}
+					if err := dec.Decode(&req); err != nil {
+						served <- err
+						return
+					}
+					if req.Execute != command {
+						served <- fmt.Errorf("got command %q, want %q", req.Execute, command)
+						return
+					}
+					if command == "qmp_capabilities" {
+						_, err = fmt.Fprintln(c, `{"return":{}}`)
+					} else {
+						err = json.NewEncoder(c).Encode(map[string]interface{}{"return": map[string]string{"status": tc.status}})
+					}
+					if err != nil {
+						served <- err
+						return
+					}
+				}
+				served <- nil
+			}()
+			type result struct {
+				got state.State
+				err error
+			}
+			resultCh := make(chan result, 1)
+			go func() { got, err := d.GetState(); resultCh <- result{got, err} }()
+			select {
+			case r := <-resultCh:
+				if r.err != nil || r.got != tc.want {
+					t.Errorf("GetState() = %v, %v; want %v, nil", r.got, r.err, tc.want)
+				}
+			case <-time.After(20 * time.Second):
+				t.Fatal("GetState timed out")
+			}
+			select {
+			case err := <-served:
+				if err != nil {
+					t.Fatal(err)
+				}
+			case <-time.After(time.Second):
+				t.Fatal("QMP fixture did not finish")
+			}
+		})
+	}
+}
