--- vendor/github.com/envoyproxy/gateway/internal/cmd/certgen_local_host_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/cmd/certgen_local_host_test.go
@@ -0,0 +1,71 @@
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
+
+	"github.com/stretchr/testify/require"
+)
+
+func TestLocalCertgenHostIdentity(t *testing.T) {
+	root := t.TempDir()
+	require.NoError(t, certGen(context.Background(), io.Discard, true, root))
+	for _, name := range []string{"envoy-gateway", "envoy", "envoy-rate-limit"} {
+		t.Run(name, func(t *testing.T) {
+			data, err := os.ReadFile(filepath.Join(root, "certs", name, "tls.crt"))
+			require.NoError(t, err)
+			block, _ := pem.Decode(data)
+			require.NotNil(t, block)
+			cert, err := x509.ParseCertificate(block.Bytes)
+			require.NoError(t, err)
+			require.NoError(t, cert.VerifyHostname("localhost"))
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
+	require.NoError(t, certGen(context.Background(), io.Discard, true, root))
+	files := map[string][]string{
+		"envoy-gateway":    {"ca.crt", "tls.crt", "tls.key"},
+		"envoy":            {"ca.crt", "tls.crt", "tls.key"},
+		"envoy-rate-limit": {"ca.crt", "tls.crt", "tls.key"},
+		"envoy-oidc-hmac":  {"hmac-secret"},
+	}
+	requireMode := func(t *testing.T, path string, want os.FileMode) {
+		t.Helper()
+		info, err := os.Stat(path)
+		require.NoError(t, err)
+		require.Equal(t, want, info.Mode().Perm(), path)
+	}
+	requireMode(t, filepath.Join(root, "certs"), 0o700)
+	for dir, names := range files {
+		t.Run(dir, func(t *testing.T) {
+			requireMode(t, filepath.Join(root, "certs", dir), 0o700)
+			entries, err := os.ReadDir(filepath.Join(root, "certs", dir))
+			require.NoError(t, err)
+			require.Len(t, entries, len(names))
+			for _, name := range names {
+				requireMode(t, filepath.Join(root, "certs", dir, name), 0o600)
+			}
+		})
+	}
+}
