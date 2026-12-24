--- /dev/null
+++ internal/factory/container/capabilities_freebsd_test.go
@@ -0,0 +1,32 @@
+//go:build freebsd
+
+package container_test
+
+import (
+	"strings"
+
+	. "github.com/onsi/ginkgo/v2"
+	. "github.com/onsi/gomega"
+
+	"github.com/cri-o/cri-o/internal/config/capabilities"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+var _ = t.Describe("FreeBSD Linux capability handling", func() {
+	It("leaves the default Linux capability set empty", func() {
+		Expect(sut.SpecSetupCapabilities(nil, nil, false)).To(Succeed())
+		Expect(sut.Spec().Config.Process.Capabilities).To(BeNil())
+	})
+
+	It("rejects an explicitly requested Linux capability", func() {
+		err := sut.SpecSetupCapabilities(&types.Capability{AddCapabilities: []string{"CHOWN"}}, nil, false)
+		Expect(err).To(HaveOccurred())
+		Expect(err.Error()).To(ContainSubstring("OCI Linux capabilities are not supported"))
+	})
+
+	It("rejects configured Linux defaults rather than silently dropping them", func() {
+		err := sut.SpecSetupCapabilities(nil, capabilities.Capabilities{"CHOWN"}, false)
+		Expect(err).To(HaveOccurred())
+		Expect(strings.Contains(err.Error(), "OCI Linux capabilities are not supported")).To(BeTrue())
+	})
+})
