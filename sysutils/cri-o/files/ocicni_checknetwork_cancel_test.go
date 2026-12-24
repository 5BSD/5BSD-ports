//go:build freebsd

package ocicni

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/containernetworking/cni/libcni"
	"github.com/containernetworking/cni/pkg/types"
)

func TestCheckNetworkCacheMissCancelAfterIPv4(t *testing.T) {
	dir := t.TempDir()
	marker := filepath.Join(dir, "ipv6-started")
	script := `#!/bin/sh
case "$6" in
inet) printf 'epair0b: flags=1\n\tinet 192.0.2.4/24\n';;
ether) printf 'epair0b: flags=1\n\tlladdr 02:00:00:00:00:01\n';;
inet6) : > "$MARKER"; exec /bin/sleep 30;;
*) exit 4;; esac
`
	if err := os.WriteFile(filepath.Join(dir, "ifconfig"), []byte(script), 0700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", dir)
	t.Setenv("MARKER", marker)
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	controlIP, controlMAC, err := getContainerDetails(ctx, nil, "sandbox", "epair0b", "-4")
	if err != nil || controlIP == nil || controlMAC == nil || controlIP.String() != "192.0.2.4/24" || controlMAC.String() != "02:00:00:00:00:01" {
		t.Fatalf("IPv4 fixture invalid: ip=%v mac=%v error=%v", controlIP, controlMAC, err)
	}
	network := &cniNetwork{name: "test", config: &libcni.NetworkConfigList{Name: "test", CNIVersion: "0.3.1"}}
	cni := libcni.NewCNIConfigWithCacheDir(nil, filepath.Join(dir, "empty-cache"), nil)
	rt := &libcni.RuntimeConf{ContainerID: "sandbox", IfName: "epair0b", NetNS: "sandbox"}
	type answer struct {
		result types.Result
		err    error
	}
	done := make(chan answer, 1)
	go func() { result, err := network.checkNetwork(ctx, rt, cni, nil, "sandbox"); done <- answer{result, err} }()
	deadline := time.NewTimer(10 * time.Second)
	defer deadline.Stop()
	for {
		if _, err := os.Stat(marker); err == nil {
			break
		} else if !os.IsNotExist(err) {
			t.Fatal(err)
		}
		select {
		case result := <-done:
			t.Fatalf("returned before IPv6 command: %v", result.err)
		case <-deadline.C:
			t.Fatal("IPv6 command did not start")
		case <-time.After(10 * time.Millisecond):
		}
	}
	cancel()
	select {
	case result := <-done:
		if result.result != nil || !errors.Is(result.err, context.Canceled) {
			t.Fatalf("got result=%v error=%v; expected canceled without partial result", result.result, result.err)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("checkNetwork did not return after cancellation")
	}
}
