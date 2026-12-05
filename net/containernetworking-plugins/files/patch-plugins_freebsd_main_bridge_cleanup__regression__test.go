--- /dev/null
+++ plugins/freebsd/main/bridge/cleanup_regression_test.go
@@ -0,0 +1,76 @@
+package main
+
+import (
+	"os"
+	"path/filepath"
+	"strings"
+	"testing"
+
+	"github.com/containernetworking/cni/pkg/skel"
+)
+
+func TestDeleteWithoutPreviousResultReleasesIPAM(t *testing.T) {
+	d := t.TempDir()
+	marker := filepath.Join(d, "del")
+	program := "#!/bin/sh\n[ \"$CNI_COMMAND\" = DEL ] || exit 9\n: > \"$MARKER\"\n"
+	if err := os.WriteFile(filepath.Join(d, "fakeipam"), []byte(program), 0700); err != nil {
+		t.Fatal(err)
+	}
+	t.Setenv("CNI_PATH", d)
+	t.Setenv("MARKER", marker)
+	args := &skel.CmdArgs{ContainerID: "test-container", IfName: "eth0", StdinData: []byte(`{"cniVersion":"0.4.0","name":"test","type":"bridge","ipam":{"type":"fakeipam"}}`)}
+	if err := cmdDel(args); err != nil {
+		t.Fatal(err)
+	}
+	if _, err := os.Stat(marker); err != nil {
+		t.Fatalf("IPAM DEL was not called: %v", err)
+	}
+}
+
+func TestDeleteWithoutPreviousResultPropagatesIPAMFailure(t *testing.T) {
+	d := t.TempDir()
+	if err := os.WriteFile(filepath.Join(d, "fakeipam"), []byte("#!/bin/sh\nexit 7\n"), 0700); err != nil {
+		t.Fatal(err)
+	}
+	t.Setenv("CNI_PATH", d)
+	args := &skel.CmdArgs{ContainerID: "test-container", IfName: "eth0", Netns: "/missing-jail", StdinData: []byte(`{"cniVersion":"0.4.0","name":"test","type":"bridge","ipam":{"type":"fakeipam"}}`)}
+	if err := cmdDel(args); err == nil {
+		t.Fatal("expected IPAM failure")
+	}
+}
+
+func TestDeleteWithoutPreviousResultOrIPAMIsNoop(t *testing.T) {
+	args := &skel.CmdArgs{ContainerID: "test-container", IfName: "eth0", StdinData: []byte(`{"cniVersion":"0.4.0","name":"test","type":"bridge"}`)}
+	if err := cmdDel(args); err != nil {
+		t.Fatal(err)
+	}
+}
+
+func TestDeleteInvalidPreviousResultStillReleasesIPAM(t *testing.T) {
+	d := t.TempDir()
+	marker := filepath.Join(d, "del")
+	if err := os.WriteFile(filepath.Join(d, "fakeipam"), []byte("#!/bin/sh\n: > \"$MARKER\"\n"), 0700); err != nil {
+		t.Fatal(err)
+	}
+	t.Setenv("CNI_PATH", d)
+	t.Setenv("MARKER", marker)
+	args := &skel.CmdArgs{ContainerID: "test-container", IfName: "eth0", StdinData: []byte(`{"cniVersion":"0.4.0","name":"test","type":"bridge","ipam":{"type":"fakeipam"},"prevResult":{"cniVersion":"invalid"}}`)}
+	if err := cmdDel(args); err == nil {
+		t.Fatal("invalid previous result must report an error")
+	}
+	if _, err := os.Stat(marker); err != nil {
+		t.Fatalf("IPAM DEL not called: %v", err)
+	}
+}
+
+func TestDeleteInvalidPreviousResultReportsIPAMFailure(t *testing.T) {
+	d := t.TempDir()
+	if err := os.WriteFile(filepath.Join(d, "fakeipam"), []byte("#!/bin/sh\nexit 7\n"), 0700); err != nil {
+		t.Fatal(err)
+	}
+	t.Setenv("CNI_PATH", d)
+	args := &skel.CmdArgs{ContainerID: "test-container", IfName: "eth0", StdinData: []byte(`{"cniVersion":"0.4.0","name":"test","type":"bridge","ipam":{"type":"fakeipam"},"prevResult":{"cniVersion":"invalid"}}`)}
+	if err := cmdDel(args); err == nil || !strings.Contains(err.Error(), "IPAM cleanup") {
+		t.Fatalf("expected both errors, got %v", err)
+	}
+}
