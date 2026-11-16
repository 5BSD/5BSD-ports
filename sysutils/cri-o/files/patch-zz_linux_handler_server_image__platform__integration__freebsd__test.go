--- /dev/null
+++ server/image_platform_integration_freebsd_test.go
@@ -0,0 +1,47 @@
+package server_test
+
+import (
+	"context"
+	"github.com/cri-o/cri-o/internal/storage"
+	"github.com/cri-o/cri-o/pkg/config"
+	. "github.com/onsi/ginkgo/v2"
+	. "github.com/onsi/gomega"
+	specs "github.com/opencontainers/image-spec/specs-go/v1"
+	imageTypes "go.podman.io/image/v5/types"
+	"go.uber.org/mock/gomock"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"runtime"
+)
+
+var _ = t.Describe("Required Linux handler image status", func() {
+	BeforeEach(func() {
+		beforeEach()
+		serverConfig.Runtimes["linux-jail"] = &config.RuntimeHandler{RequiredImageOS: "linux", RuntimePath: "/usr/local/bin/ocijail"}
+		setupSUT()
+	})
+	AfterEach(afterEach)
+	for _, os := range []string{"linux", "freebsd", "windows", ""} {
+		os := os
+		It("checks cached OCI config for "+os+" without artifact or storage creation fallback", func() {
+			id, err := storage.ParseStorageImageIDFromOutOfProcessData("2a03a6059f21e150ae84b0973863609494aad70f0a80eaeb64bddd8d92465812")
+			Expect(err).NotTo(HaveOccurred())
+			imageServerMock.EXPECT().HeuristicallyTryResolvingStringAsIDPrefix("cached").Return(&id)
+			imageServerMock.EXPECT().ImageStatusByID(gomock.Any(), id).DoAndReturn(func(ctx *imageTypes.SystemContext, _ storage.StorageImageID) (*storage.ImageResult, error) {
+				Expect(ctx.OSChoice).To(Equal("linux"))
+				Expect(ctx.ArchitectureChoice).To(Equal(runtime.GOARCH))
+				return &storage.ImageResult{ID: id, OCIConfig: &specs.Image{Platform: specs.Platform{OS: os, Architecture: runtime.GOARCH}}}, nil
+			})
+			response, err := sut.ImageStatus(context.Background(), &types.ImageStatusRequest{Image: &types.ImageSpec{Image: "cached", RuntimeHandler: "linux-jail"}})
+			Expect(err).NotTo(HaveOccurred())
+			if os == "linux" {
+				Expect(response.Image).NotTo(BeNil())
+			} else {
+				Expect(response.Image).To(BeNil())
+			}
+		})
+	}
+	It("rejects unknown pull handler before any image service operation", func() {
+		_, err := sut.PullImage(context.Background(), &types.PullImageRequest{Image: &types.ImageSpec{Image: "registry/test:tag", RuntimeHandler: "unknown"}})
+		Expect(err).To(HaveOccurred())
+	})
+})
