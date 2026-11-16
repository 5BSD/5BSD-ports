--- /dev/null
+++ pkg/drivers/qemu/qemu_network_test.go
@@ -0,0 +1,55 @@
+package qemu
+
+import (
+	"fmt"
+	"reflect"
+	"strings"
+	"testing"
+
+	"github.com/docker/machine/libmachine/drivers"
+)
+
+func TestBuiltinNetworkArgumentsLoopback(t *testing.T) {
+	for _, network := range []string{"builtin", "user"} {
+		for _, ports := range [][2]int{{2222, 2376}, {49152, 65535}} {
+			t.Run(fmt.Sprintf("%s-%d-%d", network, ports[0], ports[1]), func(t *testing.T) {
+				d := &Driver{BaseDriver: &drivers.BaseDriver{MachineName: "test-machine", SSHPort: ports[0]}, Network: network, EnginePort: ports[1]}
+				args, err := d.networkArgs()
+				if err != nil {
+					t.Fatal(err)
+				}
+				if len(args) != 2 || args[0] != "-nic" {
+					t.Fatalf("unexpected QEMU args: %q", args)
+				}
+				fields := strings.Split(args[1], ",")
+				want := []string{"user", "model=virtio", fmt.Sprintf("hostfwd=tcp:127.0.0.1:%d-:22", ports[0]), fmt.Sprintf("hostfwd=tcp:127.0.0.1:%d-:2376", ports[1]), "hostname=test-machine"}
+				if !reflect.DeepEqual(fields, want) {
+					t.Fatalf("network fields = %q; want %q", fields, want)
+				}
+				ip, err := d.GetIP()
+				if err != nil || ip != "127.0.0.1" {
+					t.Fatalf("client address %q (%v) disagrees with listeners", ip, err)
+				}
+			})
+		}
+	}
+}
+
+func TestSocketVMNetNetworkArgumentsUnchanged(t *testing.T) {
+	d := &Driver{Network: "socket_vmnet", MACAddress: "02:00:00:00:00:01"}
+	args, err := d.networkArgs()
+	want := []string{"-device", "virtio-net-pci,netdev=net0,mac=02:00:00:00:00:01", "-netdev", "socket,id=net0,fd=3"}
+	if err != nil || !reflect.DeepEqual(args, want) {
+		t.Fatalf("args=%q err=%v; want %q", args, err, want)
+	}
+}
+
+func TestUnknownNetworkArgumentsRejected(t *testing.T) {
+	for _, network := range []string{"", "bridge", "user,hostfwd=tcp::22-:22"} {
+		d := &Driver{Network: network}
+		args, err := d.networkArgs()
+		if err == nil || len(args) != 0 {
+			t.Fatalf("network %q produced args=%q err=%v", network, args, err)
+		}
+	}
+}
