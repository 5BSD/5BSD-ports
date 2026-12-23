--- /dev/null
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/ratelimit_child_freebsd_test.go
@@ -0,0 +1,480 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+//go:build amd64 || arm64 || riscv64
+
+package host
+
+// The tests in this file start a real process as the managed rate-limit
+// service: this test program itself.  TestMain recognises that role by the
+// named pipe the test put into the service's working directory, never by the
+// environment or the arguments, so the role does not depend on what the code
+// under test hands to the service.
+//
+// Every wait is for an event: a report line, the end of the output pipe, a
+// process exit or a stored runner error.  The only bound is the test
+// program's own -test.timeout.
+
+import (
+	"context"
+	"encoding/json"
+	"errors"
+	"fmt"
+	"io"
+	"os"
+	"os/exec"
+	"os/signal"
+	"path/filepath"
+	"slices"
+	"strings"
+	"syscall"
+	"testing"
+	"time"
+	"unsafe"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+)
+
+const (
+	// rateLimitTestLifeline names the pipe that marks a directory as the
+	// working directory of a test child.  The test holds the pipe's only
+	// writing end, so a child the test leaves behind for any reason reads
+	// the end of the pipe and exits.
+	rateLimitTestLifeline = "ratelimit-test.lifeline"
+	// rateLimitTestMode names the file that tells a test child what to do.
+	rateLimitTestMode = "ratelimit-test.mode"
+)
+
+// What a test child does after its report.
+const (
+	rateLimitChildStops       = "stops"        // exits 0 at SIGTERM
+	rateLimitChildIgnoresStop = "ignores-stop" // never exits by itself
+	rateLimitChildFails       = "fails"        // exits rateLimitChildFailure at once
+	rateLimitChildFinishes    = "finishes"     // exits 0 at once
+	rateLimitChildController  = "controller"   // starts the service as a controller does
+)
+
+// Exit statuses of a test child, past the 0, 1 and 2 that a test program and
+// the Go runtime use.
+const (
+	rateLimitChildFailure  = iota + 3 // the "fails" child
+	rateLimitChildBroken              // the child could not do its part
+	rateLimitChildOrphaned            // the test let go of the lifeline
+)
+
+// Values of <sys/wait.h> and <sys/procctl.h> that package syscall has no
+// names for.
+const (
+	rateLimitTestIDTypePID           = 0  // P_PID
+	rateLimitTestProcPdeathsigStatus = 12 // PROC_PDEATHSIG_STATUS
+)
+
+// rateLimitChildReport is what a test child writes to its standard output
+// once it is ready for a stop request.
+type rateLimitChildReport struct {
+	PID       int
+	ParentPID int
+	// ParentDeathSignal is the signal the kernel sends this process when
+	// its parent exits, from procctl(2) PROC_PDEATHSIG_STATUS; zero is none.
+	ParentDeathSignal int
+	Environ           []string
+}
+
+func TestMain(m *testing.M) {
+	if info, err := os.Lstat(rateLimitTestLifeline); err == nil && info.Mode()&os.ModeNamedPipe != 0 {
+		os.Exit(runRateLimitTestChild())
+	}
+	os.Exit(m.Run())
+}
+
+func rateLimitTestParentDeathSignal() (int, error) {
+	var sig int32
+	// An id of zero is the calling process.
+	_, _, errno := syscall.Syscall6(syscall.SYS_PROCCTL, rateLimitTestIDTypePID, 0,
+		rateLimitTestProcPdeathsigStatus, uintptr(unsafe.Pointer(&sig)), 0, 0)
+	if errno != 0 {
+		return 0, errno
+	}
+	return int(sig), nil
+}
+
+func runRateLimitTestChild() int {
+	broken := func(err error) int {
+		fmt.Fprintln(os.Stderr, "rate-limit test child:", err)
+		return rateLimitChildBroken
+	}
+	// A non-blocking open does not wait for a writer, and the read then
+	// reports the end of the pipe when no writer is left or none ever was.
+	lifeline, err := os.OpenFile(rateLimitTestLifeline, os.O_RDONLY|syscall.O_NONBLOCK, 0)
+	if err != nil {
+		return broken(err)
+	}
+	go func() {
+		_, _ = io.Copy(io.Discard, lifeline)
+		os.Exit(rateLimitChildOrphaned)
+	}()
+	mode, err := os.ReadFile(rateLimitTestMode)
+	if err != nil {
+		return broken(err)
+	}
+	// The stop request is caught before the report says the child is ready.
+	stop := make(chan os.Signal, 1)
+	signal.Notify(stop, syscall.SIGTERM)
+	if string(mode) == rateLimitChildController {
+		return runRateLimitTestController(stop)
+	}
+	parentDeathSignal, err := rateLimitTestParentDeathSignal()
+	if err != nil {
+		return broken(fmt.Errorf("procctl PROC_PDEATHSIG_STATUS: %w", err))
+	}
+	report := rateLimitChildReport{
+		PID:               os.Getpid(),
+		ParentPID:         os.Getppid(),
+		ParentDeathSignal: parentDeathSignal,
+		Environ:           os.Environ(),
+	}
+	if err := json.NewEncoder(os.Stdout).Encode(report); err != nil {
+		return broken(err)
+	}
+	switch string(mode) {
+	case rateLimitChildStops:
+		<-stop
+		return 0
+	case rateLimitChildIgnoresStop:
+		for {
+			<-stop
+		}
+	case rateLimitChildFails:
+		return rateLimitChildFailure
+	case rateLimitChildFinishes:
+		return 0
+	}
+	return broken(fmt.Errorf("unknown mode %q", mode))
+}
+
+// runRateLimitTestController starts the managed service the way the
+// controller does, from the directory tree its working directory lies in, and
+// then stays until it is killed.  The service's report goes to this process's
+// standard output.
+func runRateLimitTestController(stop <-chan os.Signal) int {
+	broken := func(err error) int {
+		fmt.Fprintln(os.Stderr, "rate-limit test controller:", err)
+		return rateLimitChildBroken
+	}
+	dir, err := os.Getwd()
+	if err != nil {
+		return broken(err)
+	}
+	exe, err := os.Executable()
+	if err != nil {
+		return broken(err)
+	}
+	manager := rateLimitTestInfra(filepath.Dir(dir))
+	manager.Stdout, manager.Stderr = os.Stdout, os.Stderr
+	rateLimitBinaryPath = exe
+	if err := manager.CreateOrUpdateRateLimitInfra(context.Background()); err != nil {
+		return broken(err)
+	}
+	<-stop
+	return broken(errors.New("stop request; the test kills its controller"))
+}
+
+// rateLimitTestDir makes dir the working directory of a test child with the
+// given mode and returns the lifeline the child reads.
+func rateLimitTestDir(t *testing.T, dir, mode string) *os.File {
+	t.Helper()
+	if err := os.MkdirAll(dir, 0o750); err != nil {
+		t.Fatal(err)
+	}
+	fifo := filepath.Join(dir, rateLimitTestLifeline)
+	if err := syscall.Mkfifo(fifo, 0o600); err != nil {
+		t.Fatalf("mkfifo %s: %v", fifo, err)
+	}
+	if err := os.WriteFile(filepath.Join(dir, rateLimitTestMode), []byte(mode), 0o600); err != nil {
+		t.Fatal(err)
+	}
+	// Reading and writing: the open does not wait for the child.
+	lifeline, err := os.OpenFile(fifo, os.O_RDWR, 0)
+	if err != nil {
+		t.Fatal(err)
+	}
+	t.Cleanup(func() { _ = lifeline.Close() })
+	return lifeline
+}
+
+// rateLimitTestOutput returns a pipe for the standard output of test
+// children.  Reads of output end at the test deadline.  The caller closes
+// child once the children have their copies, so that the end of output means
+// that no child is left.
+func rateLimitTestOutput(t *testing.T, ctx context.Context) (output, child *os.File) {
+	t.Helper()
+	output, child, err := os.Pipe()
+	if err != nil {
+		t.Fatal(err)
+	}
+	t.Cleanup(func() {
+		_ = child.Close()
+		_ = output.Close()
+	})
+	deadline, _ := ctx.Deadline()
+	if err := output.SetReadDeadline(deadline); err != nil {
+		t.Fatal(err)
+	}
+	return output, child
+}
+
+func readRateLimitChildReport(t *testing.T, output *os.File) rateLimitChildReport {
+	t.Helper()
+	var report rateLimitChildReport
+	if err := json.NewDecoder(output).Decode(&report); err != nil {
+		t.Fatalf("the rate-limit test child sent no report: %v", err)
+	}
+	return report
+}
+
+// awaitRateLimitChildrenGone returns when every process that had the output
+// pipe has exited.
+func awaitRateLimitChildrenGone(t *testing.T, output *os.File) {
+	t.Helper()
+	if _, err := io.Copy(io.Discard, output); err != nil {
+		t.Fatalf("the rate-limit service still runs: %v", err)
+	}
+}
+
+// rateLimitTestService is a host manager whose rate-limit service is a test
+// child.
+type rateLimitTestService struct {
+	ctx      context.Context
+	manager  *Infra
+	settings config.HostSettings
+	dataDir  string
+	certDir  string
+	output   *os.File
+	child    *os.File
+}
+
+func newRateLimitTestService(t *testing.T, mode string, grace time.Duration) *rateLimitTestService {
+	t.Helper()
+	ctx := lifecycleDeadline(t)
+	manager := rateLimitTestInfra(t.TempDir())
+	rateLimitTestCredentials(t, manager)
+	settings := rateLimitTestSettings()
+	settings.RateLimitStopGrace = grace
+	manager.hostSettings = &settings
+	dataDir := filepath.Join(manager.Paths.DataHome, "ratelimit")
+	lifeline := rateLimitTestDir(t, dataDir, mode)
+	output, child := rateLimitTestOutput(t, ctx)
+	manager.Stdout, manager.Stderr = child, os.Stderr
+	exe, err := os.Executable()
+	if err != nil {
+		t.Fatal(err)
+	}
+	rateLimitTestBinary(t, exe)
+	// The environment the test program was started with passes no setting
+	// to the service; a test names the variables it wants passed.
+	for _, variable := range os.Environ() {
+		name, _, _ := strings.Cut(variable, "=")
+		if strings.HasPrefix(name, rateLimitPassThroughPrefix) {
+			t.Setenv(name, "") // restores the variable when the test ends
+			if err := os.Unsetenv(name); err != nil {
+				t.Fatal(err)
+			}
+		}
+	}
+	t.Cleanup(func() {
+		// Without its lifeline a child that the test left running exits,
+		// so the join returns whatever the test did.
+		_ = lifeline.Close()
+		_ = manager.stopRateLimit()
+	})
+	return &rateLimitTestService{
+		ctx: ctx, manager: manager, settings: settings, dataDir: dataDir,
+		certDir: manager.Paths.CertDir("envoy-rate-limit"), output: output, child: child,
+	}
+}
+
+// start starts the service and returns its report.
+func (s *rateLimitTestService) start(t *testing.T) rateLimitChildReport {
+	t.Helper()
+	err := s.manager.CreateOrUpdateRateLimitInfra(context.Background())
+	if closeErr := s.child.Close(); closeErr != nil {
+		t.Fatal(closeErr)
+	}
+	if err != nil {
+		t.Fatalf("start the rate-limit test child: %v", err)
+	}
+	return readRateLimitChildReport(t, s.output)
+}
+
+// The service's environment is the managed settings and what the controller's
+// environment passes through by name, and nothing else of that environment.
+func TestHostRateLimitChildEnvironment(t *testing.T) {
+	service := newRateLimitTestService(t, rateLimitChildStops, 0)
+	t.Setenv("OPENAI_API_KEY", "parent-secret")
+	t.Setenv(rateLimitPassThroughPrefix+"LOG_LEVEL", "debug")
+	report := service.start(t)
+	for _, variable := range report.Environ {
+		if name, _, _ := strings.Cut(variable, "="); name == "OPENAI_API_KEY" {
+			t.Errorf("variable %s of the controller's environment reached the service", name)
+		}
+	}
+	want := append(rateLimitManagedEnvironment(service.settings, service.dataDir, service.certDir,
+		rateLimitTestRedisURL, false), "LOG_LEVEL=debug")
+	if !slices.Equal(report.Environ, want) {
+		t.Errorf("service environment:\n got %q\nwant %q", report.Environ, want)
+	}
+	if err := service.manager.stopRateLimit(); err != nil {
+		t.Fatalf("orderly stop: %v", err)
+	}
+	awaitRateLimitChildrenGone(t, service.output)
+}
+
+// The service asks the kernel for SIGKILL at the controller's death.
+func TestHostRateLimitChildParentDeathSignal(t *testing.T) {
+	service := newRateLimitTestService(t, rateLimitChildStops, 0)
+	report := service.start(t)
+	if report.ParentPID != os.Getpid() {
+		t.Fatalf("the service's parent is %d, this test is %d", report.ParentPID, os.Getpid())
+	}
+	if report.ParentDeathSignal != int(syscall.SIGKILL) {
+		t.Fatalf("the service gets signal %d when its controller exits, want SIGKILL (%d)",
+			report.ParentDeathSignal, int(syscall.SIGKILL))
+	}
+}
+
+// A controller that is killed, and so stops nothing, does not leave the
+// service behind.  The test keeps both lifelines until the end, so only the
+// controller's death can have ended the service.
+func TestHostRateLimitChildDiesWithController(t *testing.T) {
+	ctx := lifecycleDeadline(t)
+	root := t.TempDir()
+	rateLimitTestCredentials(t, rateLimitTestInfra(root))
+	rateLimitTestDir(t, filepath.Join(root, "data", "ratelimit"), rateLimitChildStops)
+	controllerDir := filepath.Join(root, "controller")
+	rateLimitTestDir(t, controllerDir, rateLimitChildController)
+	output, child := rateLimitTestOutput(t, ctx)
+	exe, err := os.Executable()
+	if err != nil {
+		t.Fatal(err)
+	}
+	controller := exec.Command(exe)
+	controller.Dir = controllerDir
+	controller.Env = []string{}
+	controller.Stdout, controller.Stderr = child, os.Stderr
+	controller.SysProcAttr = &syscall.SysProcAttr{Pdeathsig: syscall.SIGKILL}
+	if err := controller.Start(); err != nil {
+		t.Fatal(err)
+	}
+	reaped := false
+	t.Cleanup(func() {
+		if !reaped {
+			_ = controller.Process.Kill()
+			_ = controller.Wait()
+		}
+	})
+	if err := child.Close(); err != nil {
+		t.Fatal(err)
+	}
+	report := readRateLimitChildReport(t, output)
+	if report.ParentPID != controller.Process.Pid {
+		t.Fatalf("the service's parent is %d, the controller is %d", report.ParentPID, controller.Process.Pid)
+	}
+	if err := controller.Process.Kill(); err != nil {
+		t.Fatal(err)
+	}
+	err = controller.Wait()
+	reaped = true
+	var exitErr *exec.ExitError
+	if !errors.As(err, &exitErr) {
+		t.Fatalf("the controller was not killed: %v", err)
+	}
+	if status, ok := exitErr.Sys().(syscall.WaitStatus); !ok || !status.Signaled() || status.Signal() != syscall.SIGKILL {
+		t.Fatalf("the controller was not killed: %v", err)
+	}
+	awaitRateLimitChildrenGone(t, output)
+}
+
+// A service that does not stop on request is killed when the stop grace is
+// over, and the stop reports that.
+func TestHostRateLimitChildKilledAfterStopGrace(t *testing.T) {
+	// The child never stops by itself, so the outcome does not depend on
+	// the length of the grace: the smallest positive one does.
+	const grace = time.Duration(1)
+	service := newRateLimitTestService(t, rateLimitChildIgnoresStop, grace)
+	// The report follows the installation of the child's SIGTERM handler.
+	service.start(t)
+	stopped := make(chan struct{})
+	var stopErr error
+	go func() { stopErr = service.manager.stopRateLimit(); close(stopped) }()
+	lifecycleWait(t, service.ctx, stopped)
+	var exitErr *exec.ExitError
+	if !errors.As(stopErr, &exitErr) {
+		t.Fatalf("stop of a service that ignores the request: got %v", stopErr)
+	}
+	if status, ok := exitErr.Sys().(syscall.WaitStatus); !ok || !status.Signaled() || status.Signal() != syscall.SIGKILL {
+		t.Fatalf("the service was not killed: %v", stopErr)
+	}
+	if !strings.HasPrefix(stopErr.Error(), "stop host rate-limit service: ") {
+		t.Fatalf("the stop error does not say what failed: %v", stopErr)
+	}
+	awaitRateLimitChildrenGone(t, service.output)
+}
+
+// A service that exits without having been stopped is an infrastructure
+// runner error, whatever its exit status.
+func TestHostRateLimitChildExitIsRunnerError(t *testing.T) {
+	runner := string(egv1a1.LogComponentInfrastructureRunner)
+	for _, exit := range []struct {
+		mode, want string
+		status     int
+	}{
+		{
+			mode:   rateLimitChildFails,
+			want:   fmt.Sprintf("host rate-limit service: exit status %d", rateLimitChildFailure),
+			status: rateLimitChildFailure,
+		},
+		{
+			mode: rateLimitChildFinishes,
+			want: "host rate-limit service: exited without being stopped",
+		},
+	} {
+		t.Run(exit.mode, func(t *testing.T) {
+			service := newRateLimitTestService(t, exit.mode, 0)
+			updates := service.manager.errors.RunnerErrors.Subscribe(service.ctx)
+			service.start(t)
+			var runnerErr error
+			for snapshot := range updates {
+				if stored, ok := snapshot.State[runner]; ok {
+					runnerErr = stored
+					break
+				}
+			}
+			if runnerErr == nil {
+				t.Fatal("the service exited and no runner error was stored before the test deadline")
+			}
+			if runnerErr.Error() != exit.want {
+				t.Fatalf("runner error:\n got %s\nwant %s", runnerErr, exit.want)
+			}
+			var exitErr *exec.ExitError
+			if failed := errors.As(runnerErr, &exitErr); failed != (exit.status != 0) {
+				t.Fatalf("runner error %v: carries an exit error: %t", runnerErr, failed)
+			} else if failed && exitErr.ExitCode() != exit.status {
+				t.Fatalf("exit status %d, want %d", exitErr.ExitCode(), exit.status)
+			}
+			// The stop joins the exited service and reports a failed exit.
+			err := service.manager.stopRateLimit()
+			if exit.status == 0 && err != nil {
+				t.Fatalf("stop after a clean exit: %v", err)
+			}
+			if exit.status != 0 && !errors.As(err, &exitErr) {
+				t.Fatalf("stop after a failed exit lost the failure: %v", err)
+			}
+			if service.manager.rateLimitProcess != nil {
+				t.Fatal("the stop retained the exited service")
+			}
+		})
+	}
+}
