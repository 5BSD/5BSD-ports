--- /dev/null
+++ internal/oci/container_stat_linux_test.go
@@ -0,0 +1,61 @@
+package oci_test
+
+import (
+	"os"
+
+	. "github.com/onsi/ginkgo/v2"
+	. "github.com/onsi/gomega"
+
+	"github.com/cri-o/cri-o/internal/oci"
+)
+
+var _ = t.Describe("Container Linux proc stat", func() {
+	t.Describe("GetPidStartTimeFromFile", func() {
+		var statFile string
+
+		BeforeEach(func() {
+			statFile = t.MustTempFile("stat")
+		})
+		It("should fail if file doesn't exist", func() {
+			// When
+			stime, err := oci.GetPidStartTimeFromFile("not-there")
+
+			// Then
+			Expect(stime).To(BeEmpty())
+			Expect(err).To(HaveOccurred())
+		})
+		It("should fail when there are no parenthesis", func() {
+			contents := []byte("1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50 51 52")
+			Expect(os.WriteFile(statFile, contents, 0o644)).To(Succeed())
+
+			// When
+			stime, err := oci.GetPidStartTimeFromFile(statFile)
+
+			// Then
+			Expect(stime).To(BeEmpty())
+			Expect(err).To(HaveOccurred())
+		})
+		It("should fail with short file", func() {
+			contents := []byte("1 (2) 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21")
+			Expect(os.WriteFile(statFile, contents, 0o644)).To(Succeed())
+
+			// When
+			stime, err := oci.GetPidStartTimeFromFile(statFile)
+
+			// Then
+			Expect(stime).To(BeEmpty())
+			Expect(err).To(HaveOccurred())
+		})
+		It("should succeed to get start time", func() {
+			contents := []byte("1 (2) 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20 21 22 23 24 25 26 27 28 29 30 31 32 33 34 35 36 37 38 39 40 41 42 43 44 45 46 47 48 49 50 51 52")
+			Expect(os.WriteFile(statFile, contents, 0o644)).To(Succeed())
+
+			// When
+			stime, err := oci.GetPidStartTimeFromFile(statFile)
+
+			// Then
+			Expect(stime).To(Equal("22"))
+			Expect(err).ToNot(HaveOccurred())
+		})
+	})
+})
