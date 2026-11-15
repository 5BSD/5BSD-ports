--- /dev/null
+++ internal/oci/runtime_oci_portforward_freebsd.go
@@ -0,0 +1,225 @@
+package oci
+
+import (
+	"bytes"
+	"context"
+	"errors"
+	"fmt"
+	"io"
+	"net"
+	"os"
+	"os/exec"
+	"runtime"
+	"strconv"
+	"strings"
+	"syscall"
+	"time"
+	"unsafe"
+
+	"go.podman.io/storage/pkg/reexec"
+	"golang.org/x/sys/unix"
+)
+
+// Go's FreeBSD ForkExec replaces argv[0] when it exceeds the executable
+// path length. Keep this reexec key shorter than even a short absolute path.
+const freeBSDPortForwardCommand = "pf"
+
+func init() {
+	reexec.Register(freeBSDPortForwardCommand, func() {
+		if err := freeBSDPortForwardChild(os.Args[1:]); err != nil {
+			fmt.Fprintln(os.Stderr, err)
+			os.Exit(1)
+		}
+		os.Exit(0)
+	})
+}
+
+// PortForwardContainer uses a separate process to enter the sandbox VNET jail.
+// Explicit host-network targets keep the helper in the host network.
+// jail attachment changes process membership and must never run in CRI-O itself.
+// Reexec loads the executable before attachment, requiring no utility or library
+// in the sandbox image. Native and Linux child containers share this VNET.
+func (r *runtimeOCI) PortForwardContainer(ctx context.Context, c *Container, netNsPath string, port int32, stream io.ReadWriteCloser) error {
+	if netNsPath != freeBSDHostNetwork && !validPortForwardJail(netNsPath) {
+		return fmt.Errorf("invalid sandbox jail name %q", netNsPath)
+	}
+	if port < 1 || port > 65535 {
+		return fmt.Errorf("invalid port %d", port)
+	}
+	if stream == nil {
+		return errors.New("port-forward stream is nil")
+	}
+	return forwardFreeBSDPort(ctx, stream, func(childCtx context.Context) *exec.Cmd {
+		cmd := reexec.CommandContext(childCtx, freeBSDPortForwardCommand, netNsPath, strconv.Itoa(int(port)))
+		cmd.Env = []string{}
+		return cmd
+	})
+}
+
+func forwardFreeBSDPort(ctx context.Context, stream io.ReadWriteCloser, command func(context.Context) *exec.Cmd) error {
+	childCtx, cancel := context.WithCancel(ctx)
+	defer cancel()
+	defer stream.Close()
+	cmd := command(childCtx)
+	var stderr bytes.Buffer
+	cmd.Stderr = &stderr
+	stdin, err := cmd.StdinPipe()
+	if err != nil {
+		return err
+	}
+	defer stdin.Close()
+	stdout, err := cmd.StdoutPipe()
+	if err != nil {
+		return err
+	}
+	defer stdout.Close()
+	if err = cmd.Start(); err != nil {
+		return err
+	}
+
+	copied := make(chan error, 2)
+	go func() {
+		_, copyErr := io.Copy(stdin, stream)
+		// The child half-closes its socket after stdin EOF.
+		_ = stdin.Close()
+		copied <- copyErr
+	}()
+	go func() {
+		_, copyErr := io.Copy(stream, stdout)
+		copied <- copyErr
+	}()
+
+	completed := 0
+	var forwardErr error
+	select {
+	case forwardErr = <-copied:
+		completed++
+	case <-ctx.Done():
+		forwardErr = ctx.Err()
+	}
+	// Match the Linux implementation's bounded drain after one direction ends.
+	// An idle remote peer must not retain a helper after the client disconnects.
+	if completed == 1 {
+		timer := time.NewTimer(time.Second)
+		select {
+		case copyErr := <-copied:
+			completed++
+			if forwardErr == nil {
+				forwardErr = copyErr
+			}
+		case <-ctx.Done():
+			forwardErr = ctx.Err()
+		case <-timer.C:
+		}
+		timer.Stop()
+	}
+	_ = stream.Close()
+	_ = stdin.Close()
+	_ = stdout.Close()
+	// Join the copy goroutines before Wait closes its pipe descriptors.
+	for completed < 2 {
+		<-copied
+		completed++
+	}
+	// Give a successful child time to exit naturally. Canceling before Wait
+	// can turn a successful exit into context.Canceled in os/exec.
+	waited := make(chan error, 1)
+	go func() { waited <- cmd.Wait() }()
+	timer := time.NewTimer(time.Second)
+	forced := false
+	var waitErr error
+	select {
+	case waitErr = <-waited:
+	case <-ctx.Done():
+		forwardErr = ctx.Err()
+		forced = true
+		cancel()
+		waitErr = <-waited
+	case <-timer.C:
+		forced = true
+		cancel()
+		waitErr = <-waited
+	}
+	timer.Stop()
+	if forwardErr != nil {
+		return forwardErr
+	}
+	if ctx.Err() != nil {
+		return ctx.Err()
+	}
+	if waitErr != nil {
+		var exitErr *exec.ExitError
+		// A signal from our cancellation is expected after the drain deadline;
+		// genuine child failures still include their diagnostic and exit status.
+		expectedCancellation := forced && (errors.Is(waitErr, context.Canceled) || errors.As(waitErr, &exitErr) && exitErr.ProcessState.Sys().(syscall.WaitStatus).Signal() == syscall.SIGKILL)
+		if !expectedCancellation {
+			return fmt.Errorf("port-forward helper failed: %w: %s", waitErr, strings.TrimSpace(stderr.String()))
+		}
+	}
+	return nil
+}
+
+// A namespace name is supplied by the stored sandbox, never a host path or a
+// shell command. Explicitly exclude prison0 and option-like names.
+func validPortForwardJail(name string) bool {
+	if len(name) == 0 || len(name) > 255 || name == "0" || name[0] == '-' || name[0] == '.' {
+		return false
+	}
+	for _, c := range name {
+		if !(c >= 'a' && c <= 'z' || c >= 'A' && c <= 'Z' || c >= '0' && c <= '9' || c == '_' || c == '-' || c == '.') {
+			return false
+		}
+	}
+	return true
+}
+
+func freeBSDPortForwardChild(args []string) error {
+	if len(args) != 2 || (args[0] != freeBSDHostNetwork && !validPortForwardJail(args[0])) {
+		return errors.New("invalid port-forward child arguments")
+	}
+	port, err := strconv.Atoi(args[1])
+	if err != nil || port < 1 || port > 65535 {
+		return errors.New("invalid port-forward child port")
+	}
+	if args[0] != freeBSDHostNetwork {
+		// JAIL_UPDATE without JAIL_CREATE requires the existing named jail.
+		// Attaching in the same syscall avoids a name-to-JID lookup/reuse race.
+		name := append([]byte(args[0]), 0)
+		key := []byte("name\x00")
+		iov := []unix.Iovec{{Base: &key[0]}, {Base: &name[0]}}
+		iov[0].SetLen(len(key))
+		iov[1].SetLen(len(name))
+		const jailUpdateAttach = 0x02 | 0x04 // JAIL_UPDATE | JAIL_ATTACH, sys/jail.h
+		_, _, errno := unix.Syscall(unix.SYS_JAIL_SET, uintptr(unsafe.Pointer(&iov[0])), uintptr(len(iov)), jailUpdateAttach)
+		runtime.KeepAlive(key)
+		runtime.KeepAlive(name)
+		runtime.KeepAlive(iov)
+		if errno != 0 {
+			return fmt.Errorf("attach sandbox jail: %w", errno)
+		}
+	}
+	// Numeric loopback addresses avoid dependence on DNS, /etc/hosts, or an
+	// address-family preference inside the sandbox root filesystem.
+	var conn net.Conn
+	var dialErr error
+	for _, address := range []string{"127.0.0.1", "::1"} {
+		conn, dialErr = net.Dial("tcp", net.JoinHostPort(address, strconv.Itoa(port)))
+		if dialErr == nil {
+			break
+		}
+	}
+	if dialErr != nil {
+		return fmt.Errorf("connect sandbox loopback: %w", dialErr)
+	}
+	defer conn.Close()
+	go func() {
+		_, err := io.Copy(conn, os.Stdin)
+		if err != nil {
+			_ = conn.Close()
+			return
+		}
+		_ = conn.(*net.TCPConn).CloseWrite()
+	}()
+	_, err = io.Copy(os.Stdout, conn)
+	return err
+}
