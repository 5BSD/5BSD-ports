--- vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/cert_modes_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/cert_modes_test.go
@@ -0,0 +1,99 @@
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
+	"github.com/stretchr/testify/require"
+
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+)
+
+// The certificates the host infrastructure generates for itself when none
+// exist are private from the moment they are created: a directory only the
+// owner can enter, files only the owner can read.
+func TestMaybeGenerateCertificatesPrivateModes(t *testing.T) {
+	cfg, err := config.New(io.Discard, io.Discard)
+	require.NoError(t, err)
+	requireMode := func(path string, want os.FileMode) {
+		t.Helper()
+		info, err := os.Stat(path)
+		require.NoError(t, err)
+		require.Equal(t, want, info.Mode().Perm(), path)
+	}
+
+	t.Run("new directory", func(t *testing.T) {
+		certPath := filepath.Join(t.TempDir(), "certs", "envoy")
+		require.NoError(t, maybeGenerateCertificates(cfg, certPath))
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
+		require.NoError(t, os.Mkdir(certPath, 0o755))
+		require.NoError(t, os.Chmod(certPath, 0o755))
+		key := filepath.Join(certPath, "tls.key")
+		require.NoError(t, os.WriteFile(key, []byte("old"), 0o644))
+		require.NoError(t, os.Chmod(key, 0o644))
+		old, err := os.Stat(key)
+		require.NoError(t, err)
+		require.NoError(t, maybeGenerateCertificates(cfg, certPath))
+		requireMode(certPath, 0o700)
+		requireMode(key, 0o600)
+		now, err := os.Stat(key)
+		require.NoError(t, err)
+		require.False(t, os.SameFile(old, now), "the readable key file was reused")
+	})
+
+	// A complete set left readable by an earlier version is kept, and is
+	// closed to other users.
+	t.Run("existing complete readable set", func(t *testing.T) {
+		certPath := filepath.Join(t.TempDir(), "envoy")
+		require.NoError(t, os.Mkdir(certPath, 0o755))
+		require.NoError(t, os.Chmod(certPath, 0o755))
+		names := []string{"ca.crt", "tls.crt", "tls.key"}
+		for _, name := range names {
+			path := filepath.Join(certPath, name)
+			require.NoError(t, os.WriteFile(path, []byte(name), 0o644))
+			require.NoError(t, os.Chmod(path, 0o644))
+		}
+		require.NoError(t, maybeGenerateCertificates(cfg, certPath))
+		requireMode(certPath, 0o700)
+		for _, name := range names {
+			path := filepath.Join(certPath, name)
+			requireMode(path, 0o600)
+			got, err := os.ReadFile(path)
+			require.NoError(t, err)
+			require.Equal(t, name, string(got), "%s was rewritten", path)
+		}
+	})
+
+	// Certificates provisioned as symbolic links are used as they are.
+	t.Run("existing linked set", func(t *testing.T) {
+		secrets, certPath := t.TempDir(), filepath.Join(t.TempDir(), "envoy")
+		require.NoError(t, os.Mkdir(certPath, 0o700))
+		for _, name := range []string{"ca.crt", "tls.crt", "tls.key"} {
+			target := filepath.Join(secrets, name)
+			require.NoError(t, os.WriteFile(target, []byte(name), 0o600))
+			require.NoError(t, os.Chmod(target, 0o640))
+			require.NoError(t, os.Symlink(target, filepath.Join(certPath, name)))
+		}
+		require.NoError(t, maybeGenerateCertificates(cfg, certPath))
+		for _, name := range []string{"ca.crt", "tls.crt", "tls.key"} {
+			requireMode(filepath.Join(secrets, name), 0o640)
+		}
+	})
+}
