--- /dev/null
+++ vendor/github.com/envoyproxy/gateway/internal/infrastructure/host/sds_identity_test.go
@@ -0,0 +1,96 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package host
+
+import (
+	"crypto/x509"
+	"encoding/json"
+	"encoding/pem"
+	"io"
+	"os"
+	"path/filepath"
+	"testing"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/internal/crypto"
+	"github.com/envoyproxy/gateway/internal/envoygateway/config"
+	"github.com/envoyproxy/gateway/internal/infrastructure/common"
+)
+
+func TestHostSdsCertificateIdentity(t *testing.T) {
+	dir := t.TempDir()
+	if err := createSdsConfig(dir); err != nil {
+		t.Fatal(err)
+	}
+	data, err := os.ReadFile(filepath.Join(dir, common.SdsCAFilename))
+	if err != nil {
+		t.Fatal(err)
+	}
+	cfg, err := config.New(io.Discard, io.Discard)
+	if err != nil {
+		t.Fatal(err)
+	}
+	cfg.EnvoyGateway.Provider = &egv1a1.EnvoyGatewayProvider{Type: egv1a1.ProviderTypeCustom}
+	certs, err := crypto.GenerateCerts(cfg)
+	if err != nil {
+		t.Fatal(err)
+	}
+	block, _ := pem.Decode(certs.EnvoyGatewayCertificate)
+	if block == nil {
+		t.Fatal("missing gateway certificate PEM")
+	}
+	cert, err := x509.ParseCertificate(block.Bytes)
+	if err != nil {
+		t.Fatal(err)
+	}
+	name := sdsServerName(t, data, filepath.Join(dir, XdsTLSCaFilename))
+	if err := cert.VerifyHostname(name); err != nil {
+		t.Fatalf("host SDS identity does not match gateway certificate: %v", err)
+	}
+	if name != "localhost" {
+		t.Fatalf("host SDS name = %q", name)
+	}
+}
+
+func TestKubernetesSdsIdentityUnchanged(t *testing.T) {
+	name := sdsServerName(t, []byte(common.GetSdsCAConfigMapData("ca.crt")), "ca.crt")
+	if name != "envoy-gateway" {
+		t.Fatalf("Kubernetes SDS name = %q", name)
+	}
+}
+
+func sdsServerName(t *testing.T, data []byte, ca string) string {
+	t.Helper()
+	var doc struct {
+		Resources []struct {
+			ValidationContext struct {
+				TrustedCA struct {
+					Filename string `json:"filename"`
+				} `json:"trusted_ca"`
+				Names []struct {
+					Type    string `json:"san_type"`
+					Matcher struct {
+						Exact string `json:"exact"`
+					} `json:"matcher"`
+				} `json:"match_typed_subject_alt_names"`
+			} `json:"validation_context"`
+		} `json:"resources"`
+	}
+	if err := json.Unmarshal(data, &doc); err != nil {
+		t.Fatal(err)
+	}
+	if len(doc.Resources) != 1 {
+		t.Fatal("expected one SDS resource")
+	}
+	v := doc.Resources[0].ValidationContext
+	if v.TrustedCA.Filename != ca {
+		t.Fatalf("CA path = %q, want %q", v.TrustedCA.Filename, ca)
+	}
+	if len(v.Names) != 1 || v.Names[0].Type != "DNS" {
+		t.Fatal("expected one DNS SAN matcher")
+	}
+	return v.Names[0].Matcher.Exact
+}
