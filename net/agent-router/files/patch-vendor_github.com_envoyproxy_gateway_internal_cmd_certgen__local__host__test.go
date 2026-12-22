--- vendor/github.com/envoyproxy/gateway/internal/cmd/certgen_local_host_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/cmd/certgen_local_host_test.go
@@ -0,0 +1,37 @@
+package cmd
+
+import (
+	"context"
+	"crypto/x509"
+	"encoding/pem"
+	"io"
+	"os"
+	"path/filepath"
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
