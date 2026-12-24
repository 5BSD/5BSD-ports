--- /dev/null
+++ internal/oci/runtime_rss_freebsd_test.go
@@ -0,0 +1,50 @@
+package oci
+
+import (
+	"context"
+	"os"
+	"path/filepath"
+	"testing"
+)
+
+func Test5BSDRSSFeatureGate(t *testing.T) {
+	for _, tc := range []struct {
+		data string
+		ok   bool
+	}{
+		{`{"annotations":{"io.5bsd.resources.rss.max":"1"}}`, true},
+		{`{"ociVersionMin":"1.0.0","ociVersionMax":"1.2.0"}`, false},
+		{`{"annotations":{"io.5bsd.resources.rss.max":"0"}}`, false},
+		{`{"annotations":{"io.5bsd.resources.rss.max":true}}`, false},
+		{`null`, false}, {`{`, false},
+	} {
+		if err := validateRSSFeatures([]byte(tc.data)); (err == nil) != tc.ok {
+			t.Fatalf("features %s: %v", tc.data, err)
+		}
+	}
+}
+
+func Test5BSDRSSRuntimeExecutable(t *testing.T) {
+	for _, tc := range []struct {
+		name, body string
+		ok         bool
+	}{
+		{"supported", `printf '%s' '{"annotations":{"io.5bsd.resources.rss.max":"1"}}'`, true},
+		{"old runtime", `printf '%s' '{"ociVersionMin":"1.0.0","ociVersionMax":"1.2.0"}'`, false},
+		{"command failure", `exit 1`, false},
+		{"malformed", `printf 'bad-json'`, false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			path := filepath.Join(t.TempDir(), "runtime")
+			if err := os.WriteFile(path, []byte("#!/bin/sh\n[ \"$1\" = features ] || exit 2\n"+tc.body+"\n"), 0700); err != nil {
+				t.Fatal(err)
+			}
+			if err := requireRSSRuntime(context.Background(), path); (err == nil) != tc.ok {
+				t.Fatalf("runtime feature check: %v", err)
+			}
+		})
+	}
+	if err := requireRSSRuntime(context.Background(), filepath.Join(t.TempDir(), "absent")); err == nil {
+		t.Fatal("missing executable accepted")
+	}
+}
