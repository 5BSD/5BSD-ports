--- /dev/null
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/cert_modes_test.go
@@ -0,0 +1,119 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package host
+
+import (
+	"io"
+	"os"
+	"path/filepath"
+	"testing"
+
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+)
+
+// The certificates the host infrastructure generates for itself when none
+// exist are private from the moment they are created: a directory only the
+// owner can enter, files only the owner can read.
+func TestMaybeGenerateCertificatesPrivateModes(t *testing.T) {
+	cfg, err := config.New(io.Discard, io.Discard)
+	if err != nil {
+		t.Fatal(err)
+	}
+	requireMode := func(path string, want os.FileMode) {
+		t.Helper()
+		info, err := os.Stat(path)
+		if err != nil {
+			t.Fatal(err)
+		}
+		if got := info.Mode().Perm(); got != want {
+			t.Fatalf("%s has mode %04o, want %04o", path, got, want)
+		}
+	}
+
+	t.Run("new directory", func(t *testing.T) {
+		certPath := filepath.Join(t.TempDir(), "certs", "envoy")
+		if err := maybeGenerateCertificates(cfg, certPath); err != nil {
+			t.Fatal(err)
+		}
+		requireMode(filepath.Dir(certPath), 0o700)
+		requireMode(certPath, 0o700)
+		for _, name := range []string{"ca.crt", "tls.crt", "tls.key"} {
+			requireMode(filepath.Join(certPath, name), 0o600)
+		}
+	})
+
+	// A directory and a key left readable by an earlier version: the
+	// regenerated key does not reuse the readable file.
+	t.Run("existing wider directory", func(t *testing.T) {
+		certPath := filepath.Join(t.TempDir(), "envoy")
+		if err := os.Mkdir(certPath, 0o755); err != nil {
+			t.Fatal(err)
+		}
+		if err := os.Chmod(certPath, 0o755); err != nil {
+			t.Fatal(err)
+		}
+		key := filepath.Join(certPath, "tls.key")
+		if err := os.WriteFile(key, []byte("old"), 0o644); err != nil {
+			t.Fatal(err)
+		}
+		if err := os.Chmod(key, 0o644); err != nil {
+			t.Fatal(err)
+		}
+		old, err := os.Stat(key)
+		if err != nil {
+			t.Fatal(err)
+		}
+		if err := maybeGenerateCertificates(cfg, certPath); err != nil {
+			t.Fatal(err)
+		}
+		requireMode(certPath, 0o700)
+		requireMode(key, 0o600)
+		now, err := os.Stat(key)
+		if err != nil {
+			t.Fatal(err)
+		}
+		if os.SameFile(old, now) {
+			t.Fatal("the readable key file was reused")
+		}
+	})
+
+	// A complete set left readable by an earlier version is kept, and is
+	// closed to other users.
+	t.Run("existing complete readable set", func(t *testing.T) {
+		certPath := filepath.Join(t.TempDir(), "envoy")
+		if err := os.Mkdir(certPath, 0o755); err != nil {
+			t.Fatal(err)
+		}
+		if err := os.Chmod(certPath, 0o755); err != nil {
+			t.Fatal(err)
+		}
+		names := []string{"ca.crt", "tls.crt", "tls.key"}
+		for _, name := range names {
+			path := filepath.Join(certPath, name)
+			if err := os.WriteFile(path, []byte(name), 0o644); err != nil {
+				t.Fatal(err)
+			}
+			if err := os.Chmod(path, 0o644); err != nil {
+				t.Fatal(err)
+			}
+		}
+		if err := maybeGenerateCertificates(cfg, certPath); err != nil {
+			t.Fatal(err)
+		}
+		requireMode(certPath, 0o700)
+		for _, name := range names {
+			path := filepath.Join(certPath, name)
+			requireMode(path, 0o600)
+			got, err := os.ReadFile(path)
+			if err != nil {
+				t.Fatal(err)
+			}
+			if string(got) != name {
+				t.Fatalf("%s was rewritten", path)
+			}
+		}
+	})
+}
