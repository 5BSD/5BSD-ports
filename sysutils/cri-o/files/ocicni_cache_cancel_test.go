package ocicni

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"testing"

	"github.com/containernetworking/cni/libcni"
)

func TestCheckNetworkCachedResultCanceled(t *testing.T) {
	dir := t.TempDir()
	if err := os.Mkdir(filepath.Join(dir, "results"), 0700); err != nil {
		t.Fatal(err)
	}
	cache := `{"kind":"cniCacheV1","result":{"cniVersion":"0.3.1","interfaces":[],"ips":[],"dns":{}}}`
	if err := os.WriteFile(filepath.Join(dir, "results", "test-sandbox-epair0b"), []byte(cache), 0600); err != nil {
		t.Fatal(err)
	}
	network := &cniNetwork{name: "test", config: &libcni.NetworkConfigList{Name: "test", CNIVersion: "0.3.1"}}
	cni := libcni.NewCNIConfigWithCacheDir(nil, dir, nil)
	rt := &libcni.RuntimeConf{ContainerID: "sandbox", IfName: "epair0b", NetNS: "sandbox"}
	// Prove the fixture is a cache hit before exercising cancellation.
	result, err := network.checkNetwork(context.Background(), rt, cni, nil, "sandbox")
	if err != nil || result == nil {
		t.Fatalf("cache fixture invalid: result=%v error=%v", result, err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	result, err = network.checkNetwork(ctx, rt, cni, nil, "sandbox")
	if result != nil || !errors.Is(err, context.Canceled) {
		t.Fatalf("got result=%v error=%v; expected canceled without result", result, err)
	}
}
