--- /dev/null
+++ vendor/github.com/envoyproxy/gateway/internal/cmd/certgen_local_host_test.go
@@ -0,0 +1,89 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package cmd
+
+import (
+	"context"
+	"crypto/x509"
+	"encoding/pem"
+	"io"
+	"os"
+	"path/filepath"
+	"syscall"
+	"testing"
+)
+
+func TestLocalCertgenHostIdentity(t *testing.T) {
+	root := t.TempDir()
+	if err := certGen(context.Background(), io.Discard, true, root); err != nil {
+		t.Fatal(err)
+	}
+	for _, name := range []string{"envoy-gateway", "envoy", "envoy-rate-limit"} {
+		t.Run(name, func(t *testing.T) {
+			data, err := os.ReadFile(filepath.Join(root, "certs", name, "tls.crt"))
+			if err != nil {
+				t.Fatal(err)
+			}
+			block, _ := pem.Decode(data)
+			if block == nil || block.Type != "CERTIFICATE" {
+				t.Fatal("missing certificate PEM")
+			}
+			cert, err := x509.ParseCertificate(block.Bytes)
+			if err != nil {
+				t.Fatal(err)
+			}
+			if err := cert.VerifyHostname("localhost"); err != nil {
+				t.Fatalf("local certificate cannot authenticate localhost: %v", err)
+			}
+		})
+	}
+}
+
+// Every directory certgen makes under the certificate root, and every file in
+// them, is accessible to the owner alone: the keys and the HMAC secret are
+// never readable by another user, whatever umask the caller runs with.
+func TestLocalCertgenPrivateModes(t *testing.T) {
+	// A permissive umask, so that only the code's own modes can make the
+	// files private (under umask 077 the old code would pass too).
+	old := syscall.Umask(0o022)
+	t.Cleanup(func() { syscall.Umask(old) })
+	root := t.TempDir()
+	if err := certGen(context.Background(), io.Discard, true, root); err != nil {
+		t.Fatal(err)
+	}
+	files := map[string][]string{
+		"envoy-gateway":    {"ca.crt", "tls.crt", "tls.key"},
+		"envoy":            {"ca.crt", "tls.crt", "tls.key"},
+		"envoy-rate-limit": {"ca.crt", "tls.crt", "tls.key"},
+		"envoy-oidc-hmac":  {"hmac-secret"},
+	}
+	requireMode := func(t *testing.T, path string, want os.FileMode) {
+		t.Helper()
+		info, err := os.Stat(path)
+		if err != nil {
+			t.Fatal(err)
+		}
+		if got := info.Mode().Perm(); got != want {
+			t.Fatalf("%s has mode %04o, want %04o", path, got, want)
+		}
+	}
+	requireMode(t, filepath.Join(root, "certs"), 0o700)
+	for dir, names := range files {
+		t.Run(dir, func(t *testing.T) {
+			requireMode(t, filepath.Join(root, "certs", dir), 0o700)
+			entries, err := os.ReadDir(filepath.Join(root, "certs", dir))
+			if err != nil {
+				t.Fatal(err)
+			}
+			if len(entries) != len(names) {
+				t.Fatalf("%s holds %d entries, want %d", dir, len(entries), len(names))
+			}
+			for _, name := range names {
+				requireMode(t, filepath.Join(root, "certs", dir, name), 0o600)
+			}
+		})
+	}
+}
