--- /dev/null
+++ internal/oci/runtime_oci_portforward_freebsd_test.go
@@ -0,0 +1,222 @@
+package oci
+
+import (
+	"context"
+	"errors"
+	"fmt"
+	"io"
+	"net"
+	"os"
+	"os/exec"
+	"path/filepath"
+
+	"go.podman.io/storage/pkg/reexec"
+	"strings"
+	"syscall"
+	"testing"
+	"time"
+)
+
+func TestFreeBSDPortForwardHelper(t *testing.T) {
+	mode := os.Getenv("CRIO_PORT_FORWARD_TEST_HELPER")
+	if mode == "" {
+		return
+	}
+	switch mode {
+	case "dispatch":
+		if !reexec.Init() {
+			t.Fatal("port-forward reexec handler not dispatched")
+		}
+		return
+	case "host-connect":
+		if err := freeBSDPortForwardChild([]string{freeBSDHostNetwork, os.Getenv("CRIO_TEST_PORT")}); err != nil {
+			fmt.Fprintln(os.Stderr, err)
+			os.Exit(1)
+		}
+		os.Exit(0)
+	case "echo":
+		_, _ = io.Copy(os.Stdout, os.Stdin)
+		os.Exit(0)
+	case "wait":
+		fmt.Fprint(os.Stdout, "ready")
+		_, _ = io.Copy(io.Discard, os.Stdin)
+		os.Exit(0)
+	case "failure":
+		fmt.Fprint(os.Stderr, "deliberate helper failure")
+		os.Exit(7)
+	}
+	os.Exit(64)
+}
+
+func TestFreeBSDPortForward(t *testing.T) {
+	t.Run("reexec-through-short-executable-path", func(t *testing.T) {
+		path, err := os.Executable()
+		if err != nil {
+			t.Fatal(err)
+		}
+		dir := t.TempDir()
+		if err := os.Symlink(path, filepath.Join(dir, "c")); err != nil {
+			t.Fatal(err)
+		}
+		ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
+		defer cancel()
+		cmd := exec.CommandContext(ctx, "./c")
+		cmd.Dir = dir
+		cmd.Args = []string{freeBSDPortForwardCommand, "-test.run=^TestFreeBSDPortForwardHelper$"}
+		cmd.Env = append(os.Environ(), "CRIO_PORT_FORWARD_TEST_HELPER=dispatch")
+		output, err := cmd.CombinedOutput()
+		var exit *exec.ExitError
+		if ctx.Err() != nil || !errors.As(err, &exit) || exit.ExitCode() != 1 || string(output) != "invalid port-forward child arguments\n" {
+			t.Fatalf("helper did not reject arguments through registered handler: %v, %q", err, output)
+		}
+	})
+	t.Run("reject-invalid-namespace-without-dispatch-recursion", func(t *testing.T) {
+		for _, name := range []string{"", "0", "-x", ".", "../x", "a/b", "a\x00b", "a b"} {
+			if err := new(runtimeOCI).PortForwardContainer(context.Background(), nil, name, 8080, nil); err == nil {
+				t.Fatalf("accepted %q", name)
+			}
+		}
+		for _, port := range []int32{-1, 0, 65536} {
+			if err := new(runtimeOCI).PortForwardContainer(context.Background(), nil, "sandbox", port, nil); err == nil {
+				t.Fatalf("accepted port %d", port)
+			}
+		}
+		if err := new(runtimeOCI).PortForwardContainer(context.Background(), nil, "sandbox", 80, nil); err == nil {
+			t.Fatal("accepted nil stream")
+		}
+	})
+	t.Run("child-rejects-invalid-arguments-before-attachment", func(t *testing.T) {
+		for _, args := range [][]string{nil, {"0", "80"}, {"sandbox", "0"}, {"sandbox", "65536"}, {"sandbox", "bad"}} {
+			if err := freeBSDPortForwardChild(args); err == nil {
+				t.Fatalf("accepted %v", args)
+			}
+		}
+	})
+	for _, mode := range []string{"echo", "wait", "failure"} {
+		t.Run(mode, func(t *testing.T) {
+			server, client := net.Pipe()
+			defer client.Close()
+			ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
+			defer cancel()
+			var cmd *exec.Cmd
+			done := make(chan error, 1)
+			go func() {
+				done <- forwardFreeBSDPort(ctx, server, func(childCtx context.Context) *exec.Cmd {
+					path, err := os.Executable()
+					if err != nil {
+						panic(err)
+					}
+					cmd = exec.CommandContext(childCtx, path, "-test.run=^TestFreeBSDPortForwardHelper$")
+					cmd.Env = append(os.Environ(), "CRIO_PORT_FORWARD_TEST_HELPER="+mode)
+					return cmd
+				})
+			}()
+			_ = client.SetDeadline(time.Now().Add(25 * time.Second))
+			switch mode {
+			case "echo":
+				payload := "forwarded bytes\n"
+				if _, err := io.WriteString(client, payload); err != nil {
+					t.Fatal(err)
+				}
+				got := make([]byte, len(payload))
+				if _, err := io.ReadFull(client, got); err != nil {
+					t.Fatal(err)
+				}
+				if string(got) != payload {
+					t.Fatalf("got %q", got)
+				}
+				_ = client.Close()
+			case "wait":
+				ready := make([]byte, 5)
+				if _, err := io.ReadFull(client, ready); err != nil {
+					t.Fatal(err)
+				}
+				if string(ready) != "ready" {
+					t.Fatalf("got %q", ready)
+				}
+				cancel()
+			}
+			select {
+			case err := <-done:
+				if mode == "echo" && err != nil {
+					t.Fatal(err)
+				}
+				if mode == "wait" && !errors.Is(err, context.Canceled) {
+					t.Fatalf("expected cancellation, got %v", err)
+				}
+				if mode == "failure" && (err == nil || !strings.Contains(err.Error(), "deliberate helper failure")) {
+					t.Fatalf("lost helper error: %v", err)
+				}
+			case <-time.After(30 * time.Second):
+				t.Fatal("forwarder failed to terminate")
+			}
+			if cmd.ProcessState == nil {
+				t.Fatal("helper was not reaped")
+			}
+			if err := syscall.Kill(cmd.Process.Pid, 0); !errors.Is(err, syscall.ESRCH) {
+				t.Fatalf("helper still exists: %v", err)
+			}
+		})
+	}
+	t.Run("start-failure-closes-stream", func(t *testing.T) {
+		server, client := net.Pipe()
+		defer client.Close()
+		err := forwardFreeBSDPort(context.Background(), server, func(ctx context.Context) *exec.Cmd {
+			return exec.CommandContext(ctx, "/nonexistent-crio-port-forward-test")
+		})
+		if err == nil {
+			t.Fatal("missing executable accepted")
+		}
+		if _, err = client.Read(make([]byte, 1)); !errors.Is(err, io.EOF) {
+			t.Fatalf("stream not closed: %v", err)
+		}
+	})
+}
+
+func TestFreeBSDPortForwardHostNetwork(t *testing.T) {
+	for _, tt := range []struct {
+		path string
+		host bool
+		want string
+	}{
+		{"", false, ""}, {"", true, freeBSDHostNetwork}, {"sandbox", false, "sandbox"}, {"sandbox", true, "sandbox"}, {"/", false, ""}, {"/", true, ""},
+	} {
+		if got := PortForwardNamespace(tt.path, tt.host); got != tt.want {
+			t.Fatalf("target (%q,%v): got %q want %q", tt.path, tt.host, got, tt.want)
+		}
+	}
+	// A host target is explicit; invalid/empty jail names do not opt into it.
+	if validPortForwardJail(freeBSDHostNetwork) || validPortForwardJail("") {
+		t.Fatal("host target accepted as jail name")
+	}
+	listener, err := net.Listen("tcp4", "127.0.0.1:0")
+	if err != nil {
+		t.Fatal(err)
+	}
+	defer listener.Close()
+	go func() {
+		conn, err := listener.Accept()
+		if err != nil {
+			return
+		}
+		defer conn.Close()
+		_, _ = io.Copy(conn, conn)
+	}()
+	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Second)
+	defer cancel()
+	executable, err := os.Executable()
+	if err != nil {
+		t.Fatal(err)
+	}
+	cmd := exec.CommandContext(ctx, executable, "-test.run=^TestFreeBSDPortForwardHelper$")
+	_, port, err := net.SplitHostPort(listener.Addr().String())
+	if err != nil {
+		t.Fatal(err)
+	}
+	cmd.Env = append(os.Environ(), "CRIO_PORT_FORWARD_TEST_HELPER=host-connect", "CRIO_TEST_PORT="+port)
+	cmd.Stdin = strings.NewReader("host-network forwarding\n")
+	out, err := cmd.CombinedOutput()
+	if err != nil || string(out) != "host-network forwarding\n" {
+		t.Fatalf("host loopback: %v, %q", err, out)
+	}
+}
