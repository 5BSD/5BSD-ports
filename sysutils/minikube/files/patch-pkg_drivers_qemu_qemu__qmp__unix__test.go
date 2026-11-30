--- /dev/null
+++ pkg/drivers/qemu/qemu_qmp_unix_test.go
@@ -0,0 +1,159 @@
+//go:build unix
+
+package qemu
+
+import (
+	"encoding/json"
+	"errors"
+	"fmt"
+	"net"
+	"os"
+	"path/filepath"
+	"strings"
+	"testing"
+	"time"
+)
+
+type byteConn struct{ net.Conn }
+
+func (c byteConn) Read(p []byte) (int, error) {
+	if len(p) > 1 {
+		p = p[:1]
+	}
+	return c.Conn.Read(p)
+}
+
+func TestQMPUnix(t *testing.T) {
+	cases := []struct {
+		name     string
+		stage    string
+		response string
+		want     string
+		command  string
+	}{
+		{"fragmented_events", "command", `{"event":"RESET"}{"return":{"status":"running"}}`, "", "query-status"},
+		{"capability_error", "cap", `{"error":{"class":"GenericError","desc":"disabled"}}`, "GenericError: disabled", "query-status"},
+		{"command_error", "command", `{"error":{"class":"CommandNotFound","desc":"unknown command"}}`, "CommandNotFound: unknown command", "query-status"},
+		{"invalid_reply", "command", `{"other":true}`, "invalid QMP", "query-status"},
+		{"invalid_event", "command", `{"event":"","return":{}}`, "invalid QMP event", "query-status"},
+		{"128_events", "command", strings.Repeat(`{"event":"RESET"}`, 128) + `{"return":{}}`, "", "query-status"},
+		{"129_events", "command", strings.Repeat(`{"event":"RESET"}`, 129) + `{"return":{}}`, "too many QMP events", "query-status"},
+		{"malformed", "command", `{"return":!}`, "read QMP", "query-status"},
+		{"eof", "command", ``, "EOF", "query-status"},
+		{"contradictory", "command", `{"return":{},"error":{"class":"x","desc":"y"}}`, "invalid QMP", "query-status"},
+		{"nonquery_fields", "command", `{"return":{"unexpected":1}}`, "unexpected fields", "quit"},
+		{"shutdown", "command", `{"return":{}}`, "", "system_powerdown"},
+		{"invalid_greeting", "greeting", `{"notQMP":{}}`, "invalid QMP greeting", "query-status"},
+		{"too_large", "greeting", strings.Repeat(" ", 1024*1024) + `{"QMP":{}}`, "read QMP greeting", "query-status"},
+		{"timeout", "timeout", "", "read QMP greeting", "query-status"},
+	}
+	for _, tc := range cases {
+		t.Run(tc.name, func(t *testing.T) {
+			dir, err := os.MkdirTemp("/tmp", "qmp-")
+			if err != nil {
+				t.Fatal(err)
+			}
+			defer os.RemoveAll(dir)
+			path := filepath.Join(dir, "q.sock")
+			listener, err := net.Listen("unix", path)
+			if err != nil {
+				t.Fatal(err)
+			}
+			defer listener.Close()
+			done := make(chan error, 1)
+			go func() {
+				c, e := listener.Accept()
+				if e != nil {
+					done <- e
+					return
+				}
+				defer c.Close()
+				_ = c.SetDeadline(time.Now().Add(2 * time.Second))
+				if tc.stage == "timeout" {
+					time.Sleep(250 * time.Millisecond)
+					done <- nil
+					return
+				}
+				if tc.stage == "greeting" {
+					_, e = fmt.Fprint(c, tc.response)
+					done <- e
+					return
+				}
+				for _, p := range []string{`{"QM`, `P":{"version":{},"capabilities":[]}}`} {
+					if _, e = fmt.Fprint(c, p); e != nil {
+						done <- e
+						return
+					}
+				}
+				dec := json.NewDecoder(c)
+				var cmd map[string]string
+				if e = dec.Decode(&cmd); e != nil {
+					done <- e
+					return
+				}
+				if cmd["execute"] != "qmp_capabilities" {
+					done <- fmt.Errorf("unexpected command %v", cmd)
+					return
+				}
+				if tc.stage == "cap" {
+					_, e = fmt.Fprint(c, tc.response)
+					done <- e
+					return
+				}
+				if _, e = fmt.Fprint(c, `{"event":"READY"}{"return":{}}`); e != nil {
+					done <- e
+					return
+				}
+				if e = dec.Decode(&cmd); e != nil {
+					done <- e
+					return
+				}
+				if cmd["execute"] != tc.command {
+					done <- fmt.Errorf("unexpected command %v", cmd)
+					return
+				}
+				for _, part := range []string{tc.response[:len(tc.response)/2], tc.response[len(tc.response)/2:]} {
+					if _, e = fmt.Fprint(c, part); e != nil {
+						done <- e
+						return
+					}
+				}
+				done <- nil
+			}()
+			c, err := net.DialTimeout("unix", path, time.Second)
+			if err != nil {
+				t.Fatal(err)
+			}
+			defer c.Close()
+			timeout := time.Second
+			if tc.stage == "timeout" {
+				timeout = 100 * time.Millisecond
+			}
+			var conn net.Conn = c
+			if tc.name == "fragmented_events" {
+				conn = byteConn{c}
+			}
+			result, err := qmpExchange(conn, tc.command, timeout)
+			if tc.stage == "timeout" && !errors.Is(err, os.ErrDeadlineExceeded) {
+				t.Fatalf("timeout error does not wrap deadline: %v", err)
+			}
+			if tc.want == "" && err != nil {
+				t.Fatalf("unexpected error: %v", err)
+			}
+			if tc.want != "" && (err == nil || !strings.Contains(err.Error(), tc.want)) {
+				t.Fatalf("want %q, got %v", tc.want, err)
+			}
+			if tc.name == "fragmented_events" && result["status"] != "running" {
+				t.Fatalf("result: %v", result)
+			}
+			select {
+			case e := <-done:
+				if e != nil && tc.stage != "greeting" {
+					t.Fatal(e)
+				}
+			case <-time.After(3 * time.Second):
+				t.Fatal("server failed to finish")
+			}
+		})
+	}
+}
