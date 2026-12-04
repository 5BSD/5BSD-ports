--- /dev/null
+++ internal/lib/sandbox/infra_linux_test.go
@@ -0,0 +1,57 @@
+package sandbox_test
+
+import (
+	libsandbox "github.com/cri-o/cri-o/internal/lib/sandbox"
+	. "github.com/onsi/ginkgo/v2"
+	. "github.com/onsi/gomega"
+	"os"
+	"path/filepath"
+)
+
+var _ = Describe("Sandbox", func() {
+	Context("SetupShm", func() {
+		shmSize := int64(libsandbox.DefaultShmSize)
+		mountLabel := "system_u:object_r:container_file_t:s0:c1,c2"
+
+		It("should fail if shm size is <= 0", func() {
+			// When
+			shmSize = int64(-1)
+			dir := t.MustTempDir("shmsetup-test-")
+
+			// When
+			res, err := libsandbox.SetupShm(dir, mountLabel, shmSize)
+
+			// Then
+			Expect(err).To(HaveOccurred())
+			Expect(res).To(BeEmpty())
+		})
+
+		It("should fail if mount label is empty", func() {
+			// When
+			mountLabel = ""
+			dir := t.MustTempDir("shmsetup-test-")
+
+			// When
+			res, err := libsandbox.SetupShm(dir, mountLabel, shmSize)
+
+			// Then
+			Expect(err).To(HaveOccurred())
+			Expect(res).To(BeEmpty())
+		})
+
+		It("should fail if dir already exists", func() {
+			// Given
+			dir := t.MustTempDir("shmsetup-test-")
+			shmPath := filepath.Join(dir, "shm")
+			err := os.Mkdir(shmPath, 0o700)
+			Expect(err).ToNot(HaveOccurred())
+
+			// When
+			res, err := libsandbox.SetupShm(dir, mountLabel, shmSize)
+
+			// Then
+			Expect(err).To(HaveOccurred())
+			Expect(res).To(BeEmpty())
+		})
+	})
+})
