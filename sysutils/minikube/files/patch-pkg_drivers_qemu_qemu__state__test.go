--- /dev/null
+++ pkg/drivers/qemu/qemu_state_test.go
@@ -0,0 +1,98 @@
+package qemu
+
+import (
+	"errors"
+	"fmt"
+	"os"
+	"syscall"
+	"testing"
+
+	"github.com/docker/machine/libmachine/state"
+)
+
+func TestGetStateInjected(t *testing.T) {
+	cases := []struct {
+		name                      string
+		data                      string
+		readErr, probeErr, qmpErr error
+		status                    string
+		windows                   bool
+		want                      state.State
+		wantErr                   error
+		wantQMP                   int
+	}{
+		{name: "missing", readErr: fmt.Errorf("read: %w", os.ErrNotExist), want: state.Stopped},
+		{name: "read permission", readErr: os.ErrPermission, want: state.Error, wantErr: os.ErrPermission},
+		{name: "read io", readErr: syscall.EIO, want: state.Error, wantErr: syscall.EIO},
+		{name: "invalid", data: "x", want: state.Error, wantErr: syscall.EINVAL},
+		{name: "zero", data: "0", want: state.Error, wantErr: syscall.EINVAL},
+		{name: "negative", data: "-1", want: state.Error, wantErr: syscall.EINVAL},
+		{name: "absent", data: "42", probeErr: fmt.Errorf("probe: %w", syscall.ESRCH), want: state.Stopped},
+		{name: "probe denied", data: "42", probeErr: fmt.Errorf("probe: %w", syscall.EPERM), want: state.Error, wantErr: syscall.EPERM},
+		{name: "running", data: "42", status: "running", want: state.Running, wantQMP: 1},
+		{name: "paused", data: "42", status: "paused", want: state.Paused, wantQMP: 1},
+		{name: "shutdown", data: "42", status: "shutdown", want: state.Stopped, wantQMP: 1},
+		{name: "other", data: "42", status: "guest-panicked", want: state.None, wantQMP: 1},
+		{name: "qmp error", data: "42", qmpErr: syscall.EIO, want: state.Error, wantErr: syscall.EIO, wantQMP: 1},
+		{name: "windows skips pid", windows: true, status: "running", want: state.Running, wantQMP: 1},
+	}
+	for _, tc := range cases {
+		t.Run(tc.name, func(t *testing.T) {
+			d := NewDriver("x", t.TempDir()).(*Driver)
+			reads, probes, queries := 0, 0, 0
+			read := func(string) ([]byte, error) { reads++; return []byte(tc.data), tc.readErr }
+			probe := func(int) error { probes++; return tc.probeErr }
+			qmp := func(cmd string) (map[string]interface{}, error) {
+				queries++
+				if cmd != "query-status" {
+					t.Fatal(cmd)
+				}
+				return map[string]interface{}{"status": tc.status}, tc.qmpErr
+			}
+			got, err := d.getState(read, probe, qmp, func(f func() error) error { return f() }, tc.windows)
+			if got != tc.want || queries != tc.wantQMP {
+				t.Fatalf("state=%v queries=%d err=%v", got, queries, err)
+			}
+			if tc.wantErr == nil && err != nil {
+				t.Fatal(err)
+			}
+			if tc.wantErr != nil {
+				if err == nil {
+					t.Fatal("missing error")
+				}
+				if tc.wantErr != syscall.EINVAL && !errors.Is(err, tc.wantErr) {
+					t.Fatalf("lost cause %v", err)
+				}
+			}
+			if tc.windows && (reads != 0 || probes != 0) {
+				t.Fatal("windows used pid file")
+			}
+		})
+	}
+}
+
+func TestGetStateRetryAndReplacement(t *testing.T) {
+	d := NewDriver("x", t.TempDir()).(*Driver)
+	q := 0
+	got, err := d.getState(func(string) ([]byte, error) { return []byte("42"), nil }, func(int) error { return nil }, func(string) (map[string]interface{}, error) {
+		q++
+		if q == 1 {
+			return nil, syscall.EAGAIN
+		}
+		return map[string]interface{}{"status": "running"}, nil
+	}, func(f func() error) error {
+		if err := f(); !errors.Is(err, syscall.EAGAIN) {
+			return fmt.Errorf("first retry: %v", err)
+		}
+		return f()
+	}, false)
+	if err != nil || got != state.Running || q != 2 {
+		t.Fatalf("state=%v calls=%d err=%v", got, q, err)
+	}
+	replacement := "42"
+	q = 0
+	got, err = d.getState(func(string) ([]byte, error) { return []byte(replacement), nil }, func(int) error { replacement = "123"; return syscall.ESRCH }, func(string) (map[string]interface{}, error) { q++; return nil, nil }, func(f func() error) error { return f() }, false)
+	if err != nil || got != state.Stopped || replacement != "123" || q != 0 {
+		t.Fatalf("replacement=%q state=%v calls=%d err=%v", replacement, got, q, err)
+	}
+}
