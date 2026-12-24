//go:build freebsd

package ocicni

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"
)

func testIfconfigCancelClosesInheritedOutput(t *testing.T, duringMAC bool) {
	t.Helper()
	dir := t.TempDir()
	marker := filepath.Join(dir, "started")
	script := "#!/bin/sh\n/bin/sleep 7 &\n: > \"$MARKER\"\nwait\n"
	if duringMAC {
		script = "#!/bin/sh\nif [ \"$6\" = inet ]; then printf 'epair0b: flags=1\\n\\tinet 192.0.2.4/24\\n'; exit 0; fi\n/bin/sleep 7 &\n: > \"$MARKER\"\nwait\n"
	}
	if err := os.WriteFile(filepath.Join(dir, "ifconfig"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir)
	t.Setenv("MARKER", marker)
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	go func() { _, _, err := getContainerDetails(ctx, nil, "sandbox", "epair0b", "-4"); done <- err }()
	deadline := time.NewTimer(10 * time.Second)
	defer deadline.Stop()
	for {
		if _, err := os.Stat(marker); err == nil {
			break
		} else if !os.IsNotExist(err) {
			t.Fatal(err)
		}
		select {
		case err := <-done:
			t.Fatalf("exited before marker: %v", err)
		case <-deadline.C:
			t.Fatal("subprocess did not start")
		case <-time.After(10 * time.Millisecond):
		}
	}
	cancel()
	select {
	case err := <-done:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("expected canceled, got %v", err)
		}
	case <-time.After(4 * time.Second):
		t.Fatal("inherited output pipe kept canceled request open")
	}
}

func TestIfconfigCancelClosesInheritedOutput(t *testing.T) {
	t.Run("address", func(t *testing.T) { testIfconfigCancelClosesInheritedOutput(t, false) })
	t.Run("mac", func(t *testing.T) { testIfconfigCancelClosesInheritedOutput(t, true) })
}

func TestIfconfigExitedChildRetainsOutputIsError(t *testing.T) {
	dir := t.TempDir()
	script := "#!/bin/sh\n/bin/sleep 7 &\nprintf 'epair0b: flags=1\\n\\tinet 192.0.2.4/24\\n'\nexit 0\n"
	if err := os.WriteFile(filepath.Join(dir, "ifconfig"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir)
	_, _, err := getContainerDetails(context.Background(), nil, "sandbox", "epair0b", "-4")
	if !errors.Is(err, exec.ErrWaitDelay) {
		t.Fatalf("want pipe-drain error, got %v", err)
	}
}
