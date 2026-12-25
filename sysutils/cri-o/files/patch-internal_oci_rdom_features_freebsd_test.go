--- /dev/null
+++ internal/oci/rdom_features_freebsd_test.go
@@ -0,0 +1,95 @@
+package oci
+
+import (
+	"context"
+	"os"
+	"path/filepath"
+	"testing"
+)
+
+const rdomSample = `{"annotations":{"io.5bsd.resources.rss.max":"1","io.5bsd.resources.rdom":"{\"version\":1,\"client\":[\"resources\",\"rdom-sweep\",\"readback\",\"stop_requested\"],\"enforce\":[],\"ignored\":[\"process.oomScoreAdj\"],\"readback_version\":1,\"kernel_features\":1}"}}`
+
+func Test5BSDRDOMFeaturesParse(t *testing.T) {
+	for _, tc := range []struct {
+		name    string
+		data    string
+		present bool
+		err     bool
+	}{
+		{"ocijail 27", rdomSample, true, false},
+		{"old runtime without the key", `{"annotations":{"io.5bsd.resources.rss.max":"1"}}`, false, false},
+		{"no annotations at all", `{"ociVersionMin":"1.0.0"}`, false, false},
+		{"kernel without rdom", `{"annotations":{"io.5bsd.resources.rdom":"{\"version\":1,\"client\":[],\"enforce\":[],\"kernel_features\":null}"}}`, true, false},
+		{"wrong version", `{"annotations":{"io.5bsd.resources.rdom":"{\"version\":2}"}}`, true, true},
+		{"missing version", `{"annotations":{"io.5bsd.resources.rdom":"{}"}}`, true, true},
+		{"value not a string", `{"annotations":{"io.5bsd.resources.rdom":true}}`, true, true},
+		{"value not json", `{"annotations":{"io.5bsd.resources.rdom":"nope"}}`, true, true},
+		{"features not json", `{`, false, true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			_, present, err := parseRDOMFeatures([]byte(tc.data))
+			if present != tc.present || (err != nil) != tc.err {
+				t.Fatalf("present=%v err=%v, want present=%v err=%v", present, err, tc.present, tc.err)
+			}
+		})
+	}
+}
+
+func Test5BSDRDOMFeaturesAccessors(t *testing.T) {
+	f, present, err := parseRDOMFeatures([]byte(rdomSample))
+	if err != nil || !present {
+		t.Fatalf("sample: present=%v err=%v", present, err)
+	}
+	for _, name := range []string{"resources", "rdom-sweep", "readback", "stop_requested"} {
+		if !f.HasClient(name) {
+			t.Fatalf("client %s missing", name)
+		}
+	}
+	if f.HasClient("create") {
+		t.Fatal("unadvertised client operation reported")
+	}
+	// E5-0 enables nothing: the runtime enforces no control through domains.
+	for _, name := range []string{"cpu.quota", "memory.limit"} {
+		if f.Enforces(name) {
+			t.Fatalf("%s reported enforced", name)
+		}
+	}
+	if !f.KernelHas(0x1) || f.KernelHas(0x4) || f.KernelHas(0x5) {
+		t.Fatalf("kernel bits: %v", f.KernelFeatures)
+	}
+	if !containsString(f.Ignored, "process.oomScoreAdj") {
+		t.Fatal("ignored OCI fields not reported")
+	}
+	var none RDOMFeatures
+	if none.KernelHas(0) && none.KernelFeatures == nil && none.KernelHas(0x1) {
+		t.Fatal("a kernel without rdom has bits")
+	}
+}
+
+func Test5BSDRDOMRuntimeProbe(t *testing.T) {
+	for _, tc := range []struct {
+		name, body string
+		present    bool
+		ok         bool
+	}{
+		{"supported", `printf '%s' '` + rdomSample + `'`, true, true},
+		{"old runtime", `printf '%s' '{"ociVersionMin":"1.0.0"}'`, false, true},
+		{"command failure", `exit 1`, false, false},
+		{"malformed", `printf 'bad-json'`, false, false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			path := filepath.Join(t.TempDir(), "runtime")
+			script := "#!/bin/sh\n[ \"$1\" = features ] || exit 2\n" + tc.body + "\n"
+			if err := os.WriteFile(path, []byte(script), 0700); err != nil {
+				t.Fatal(err)
+			}
+			_, present, err := probeRDOMRuntime(context.Background(), path)
+			if (err == nil) != tc.ok || present != tc.present {
+				t.Fatalf("probe: present=%v err=%v", present, err)
+			}
+		})
+	}
+	if _, _, err := probeRDOMRuntime(context.Background(), filepath.Join(t.TempDir(), "absent")); err == nil {
+		t.Fatal("missing executable accepted")
+	}
+}
