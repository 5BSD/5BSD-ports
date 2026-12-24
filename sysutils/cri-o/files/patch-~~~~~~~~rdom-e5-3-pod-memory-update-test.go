--- /dev/null
+++ server/sandbox_memory_update_freebsd_test.go
@@ -0,0 +1,76 @@
+//go:build freebsd
+
+package server_test
+
+import (
+	"context"
+
+	"github.com/cri-o/cri-o/internal/oci"
+	"github.com/cri-o/cri-o/server"
+	. "github.com/onsi/ginkgo/v2"
+	. "github.com/onsi/gomega"
+	specs "github.com/opencontainers/runtime-spec/specs-go"
+	"go.uber.org/mock/gomock"
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// E5-3 review 1 H2: on a runtime that enforces memory limits the pod memory
+// limit is applied to the pod domain through the infra container's update, and
+// a CPU-only resize of a pod that has one keeps it.  Red before the fix: both
+// were refused with "pod hard memory limits are unsupported on FreeBSD".
+var _ = t.Describe("FreeBSD pod memory updates", func() {
+	var restore func()
+	BeforeEach(func() {
+		beforeEach()
+		serverConfig.NRI.Enabled = false
+		serverConfig.InternalRepair = false
+		serverConfig.InternalWipe = false
+		serverConfig.AutoReloadRegistries = false
+		setupSUT()
+		testContainer.SetSpec(&specs.Spec{Annotations: map[string]string{"pod-linux-overhead.crio.io": "null"}, Linux: &specs.Linux{Resources: &specs.LinuxResources{CPU: &specs.LinuxCPU{}}}})
+		testContainer.SetState(&oci.ContainerState{State: specs.State{Status: oci.ContainerStateRunning}})
+		addContainerAndSandbox()
+		sut.Runtime().SetImagePolicyTestRuntime(testContainer, ociRuntimeMock)
+		restore = server.SetRDOMCapsForTest(oci.RDOMCaps{CPUQuota: true, MemoryLimit: true})
+	})
+	AfterEach(func() {
+		restore()
+		if sut != nil {
+			Expect(sut.StopStreamServer()).To(Succeed())
+		}
+		afterEach()
+	})
+	It("sends the pod memory limit to the runtime and publishes it", func() {
+		ociRuntimeMock.EXPECT().UpdateContainer(gomock.Any(), testContainer, gomock.Any()).DoAndReturn(func(_ context.Context, _ *oci.Container, r *specs.LinuxResources) error {
+			Expect(r.Memory).NotTo(BeNil())
+			Expect(r.Memory.Limit).NotTo(BeNil())
+			Expect(*r.Memory.Limit).To(Equal(int64(64 << 20)))
+			return nil
+		})
+		response, err := sut.UpdatePodSandboxResources(context.Background(), &types.UpdatePodSandboxResourcesRequest{PodSandboxId: testSandbox.ID(), Resources: &types.LinuxContainerResources{CpuShares: 2, MemoryLimitInBytes: 64 << 20}})
+		Expect(err).NotTo(HaveOccurred())
+		Expect(response).NotTo(BeNil())
+		Expect(testSandbox.PodLinuxResources().MemoryLimitInBytes).To(Equal(int64(64 << 20)))
+	})
+	It("keeps the pod memory limit on an overhead-only update", func() {
+		testSandbox.PublishPodResources(&types.LinuxContainerResources{CpuShares: 2, MemoryLimitInBytes: 64 << 20}, nil)
+		ociRuntimeMock.EXPECT().UpdateContainer(gomock.Any(), testContainer, gomock.Any()).DoAndReturn(func(_ context.Context, _ *oci.Container, r *specs.LinuxResources) error {
+			Expect(r.Memory).NotTo(BeNil())
+			Expect(r.Memory.Limit).NotTo(BeNil())
+			Expect(*r.Memory.Limit).To(Equal(int64(64 << 20)))
+			return nil
+		})
+		_, err := sut.UpdatePodSandboxResources(context.Background(), &types.UpdatePodSandboxResourcesRequest{PodSandboxId: testSandbox.ID(), Overhead: &types.LinuxContainerResources{CpuShares: 2}})
+		Expect(err).NotTo(HaveOccurred())
+	})
+	It("clears the pod domain's limit when the pod no longer has one", func() {
+		ociRuntimeMock.EXPECT().UpdateContainer(gomock.Any(), testContainer, gomock.Any()).DoAndReturn(func(_ context.Context, _ *oci.Container, r *specs.LinuxResources) error {
+			Expect(r.Memory).NotTo(BeNil())
+			Expect(r.Memory.Limit).NotTo(BeNil())
+			Expect(*r.Memory.Limit).To(Equal(int64(-1)))
+			return nil
+		})
+		_, err := sut.UpdatePodSandboxResources(context.Background(), &types.UpdatePodSandboxResourcesRequest{PodSandboxId: testSandbox.ID(), Resources: &types.LinuxContainerResources{CpuShares: 2}})
+		Expect(err).NotTo(HaveOccurred())
+	})
+})
