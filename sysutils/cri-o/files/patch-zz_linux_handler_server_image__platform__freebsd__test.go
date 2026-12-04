--- /dev/null
+++ server/image_platform_freebsd_test.go
@@ -0,0 +1,131 @@
+package server
+
+import (
+	"encoding/json"
+	"github.com/cri-o/cri-o/internal/annotations"
+	storage "github.com/cri-o/cri-o/internal/storage"
+	config "github.com/cri-o/cri-o/pkg/config"
+	specs "github.com/opencontainers/image-spec/specs-go/v1"
+	imageTypes "go.podman.io/image/v5/types"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"reflect"
+	"runtime"
+	"testing"
+)
+
+func platformServer() *Server {
+	s := &Server{}
+	s.config.DefaultRuntime = "ocijail"
+	s.config.Runtimes = config.Runtimes{"ocijail": {}, "linux-jail": {RequiredImageOS: "linux", RuntimePath: "/usr/local/bin/ocijail", RuntimeRoot: "/var/run/ocijail"}}
+	return s
+}
+func TestRequiredImagePlatformMetadata(t *testing.T) {
+	for _, tt := range []struct {
+		name, os, arch string
+		missing, good  bool
+	}{
+		{"linux", "linux", runtime.GOARCH, false, true},
+		{"native", "freebsd", runtime.GOARCH, false, false},
+		{"other arch", "linux", "wrong", false, false},
+		{"empty", "", "", false, false},
+		{"artifact", "", "", true, false},
+	} {
+		t.Run(tt.name, func(t *testing.T) {
+			image := &storage.ImageResult{OCIConfig: &specs.Image{Platform: specs.Platform{OS: tt.os, Architecture: tt.arch}}}
+			if tt.missing {
+				image.OCIConfig = nil
+			}
+			if (verifyRequiredImage("linux", image) == nil) != tt.good {
+				t.Fatal("unexpected platform acceptance")
+			}
+			if err := verifyRequiredImage("", image); err != nil {
+				t.Fatal("mixed handler changed", err)
+			}
+		})
+	}
+	if verifyRequiredImage("linux", nil) == nil {
+		t.Fatal("nil config accepted")
+	}
+}
+func TestRequiredImageContextDoesNotMutateSharedSelection(t *testing.T) {
+	base := &imageTypes.SystemContext{OSChoice: "freebsd", ArchitectureChoice: "amd64", VariantChoice: "old", SignaturePolicyPath: "/policy"}
+	got := imagePlatformContext(base, "linux")
+	if got == base || base.OSChoice != "freebsd" || got.OSChoice != "linux" || got.ArchitectureChoice != runtime.GOARCH || got.VariantChoice != "" || got.SignaturePolicyPath != "/policy" {
+		t.Fatal("incorrect context isolation")
+	}
+	mixed := imagePlatformContext(base, "")
+	if !reflect.DeepEqual(mixed, base) {
+		t.Fatal("mixed platform context changed")
+	}
+}
+func TestRequiredImageSandboxReceiptRestartAndForgery(t *testing.T) {
+	s := platformServer()
+	req := &types.RunPodSandboxRequest{RuntimeHandler: "linux-jail", Config: &types.PodSandboxConfig{Annotations: map[string]string{"user": "kept"}}}
+	bound, err := s.bindSandboxImagePolicy(req)
+	if err != nil || !reflect.DeepEqual(bound, req) || bound.Config.Annotations[imagePolicyReceipt] != "" {
+		t.Fatal("caller metadata changed", err)
+	}
+	_, receipt, err := s.config.RequiredImagePolicy("linux-jail")
+	if err != nil {
+		t.Fatal(err)
+	}
+	raw, err := json.Marshal(receipt)
+	if err != nil {
+		t.Fatal(err)
+	}
+	var restored string
+	if err = json.Unmarshal(raw, &restored); err != nil {
+		t.Fatal(err)
+	}
+	fresh := platformServer()
+	if _, err = fresh.validateSandboxImageReceipt("linux-jail", restored); err != nil {
+		t.Fatal(err)
+	}
+	if _, err = fresh.validateSandboxImageReceipt("linux-jail", ""); err == nil {
+		t.Fatal("missing receipt accepted")
+	}
+	fresh.config.Runtimes["linux-jail"].RuntimePath = "/changed"
+	if _, err = fresh.validateSandboxImageReceipt("linux-jail", restored); err == nil {
+		t.Fatal("runtime drift accepted")
+	}
+	fresh.config.Runtimes["linux-jail"].RequiredImageOS = ""
+	if _, err = fresh.validateSandboxImageReceipt("linux-jail", restored); err == nil {
+		t.Fatal("policy removal accepted")
+	}
+	req.Config.Annotations[imagePolicyReceipt] = receipt
+	if _, err = s.bindSandboxImagePolicy(req); err == nil {
+		t.Fatal("caller receipt accepted")
+	}
+}
+
+func TestRequiredImagePullKeysSeparatePolicy(t *testing.T) {
+	base := pullArguments{image: "registry/test:tag", runtimeHandler: "ocijail"}
+	linux := base
+	linux.runtimeHandler = "linux-jail"
+	linux.requiredImageOS = "linux"
+	linux.policyReceipt = "v1:old"
+	changed := linux
+	changed.policyReceipt = "v1:new"
+	entries := map[pullArguments]bool{base: true, linux: true, changed: true}
+	if len(entries) != 3 {
+		t.Fatal("platform pulls coalesced")
+	}
+}
+
+func TestRequiredImageSandboxRejectsPersistedMetadataAliases(t *testing.T) {
+	s := platformServer()
+	for _, key := range []string{imagePolicyReceipt, annotations.Annotations, annotations.RuntimeHandler} {
+		for _, labels := range []bool{false, true} {
+			request := &types.RunPodSandboxRequest{RuntimeHandler: "linux-jail", Config: &types.PodSandboxConfig{}}
+			values := map[string]string{key: "forged"}
+			if labels {
+				request.Config.Labels = values
+			} else {
+				request.Config.Annotations = values
+			}
+			if _, err := s.bindSandboxImagePolicy(request); err == nil {
+				t.Fatalf("persisted authority alias %s accepted", key)
+			}
+		}
+	}
+}
