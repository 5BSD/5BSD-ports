--- /dev/null
+++ pkg/validate/container_freebsd.go
@@ -0,0 +1,104 @@
+//go:build freebsd
+
+/*
+Copyright 2026 The Kubernetes Authors.
+
+Licensed under the Apache License, Version 2.0 (the "License");
+you may not use this file except in compliance with the License.
+You may obtain a copy of the License at
+
+    http://www.apache.org/licenses/LICENSE-2.0
+
+Unless required by applicable law or agreed to in writing, software
+distributed under the License is distributed on an "AS IS" BASIS,
+WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
+See the License for the specific language governing permissions and
+limitations under the License.
+*/
+
+package validate
+
+import (
+	"time"
+
+	. "github.com/onsi/ginkgo/v2"
+	. "github.com/onsi/gomega"
+	internalapi "k8s.io/cri-api/pkg/apis"
+	runtimeapi "k8s.io/cri-api/pkg/apis/runtime/v1"
+
+	"sigs.k8s.io/cri-tools/pkg/framework"
+)
+
+// The FreeBSD sibling of container_linux.go's OOM spec (5BSD design
+// kubernetes-e5-runtime-enforcement.md 3.5 and 6.2, slice E5-3).  A memory
+// limit on 5BSD refuses the page instead of killing: the process takes SIGBUS
+// (BUS_OOMERR) and its runtime decides the exit code (a shell dies by the
+// signal, 128+10), and CRI-O reports OOMKilled from the resource domain's
+// evidence.  So, unlike the Linux spec: no memory-swap field (refused on
+// FreeBSD: swap is not limited), the memory is touched in user space (a read(2)
+// into an uncharged buffer fails with EFAULT and is no OOM), and the exit code
+// is asserted non-zero, never 137.  Needs a node whose runtime and kernel
+// enforce memory limits (RDOM_CAP_MEMORY).
+var _ = framework.KubeDescribe("Container OOM (FreeBSD resource domain)", func() {
+	f := framework.NewDefaultCRIFramework()
+
+	var (
+		rc internalapi.RuntimeService
+		ic internalapi.ImageManagerService
+	)
+
+	BeforeEach(func() {
+		rc = f.CRIClient.CRIRuntimeClient
+		ic = f.CRIClient.CRIImageClient
+	})
+
+	Context("runtime should output OOMKilled reason", func() {
+		var (
+			podID     string
+			podConfig *runtimeapi.PodSandboxConfig
+		)
+
+		BeforeEach(func(ctx SpecContext) {
+			podID, podConfig = framework.CreatePodSandboxForContainer(ctx, rc)
+		})
+
+		AfterEach(func(ctx SpecContext) {
+			By("stop PodSandbox")
+			Expect(rc.StopPodSandbox(ctx, podID)).NotTo(HaveOccurred())
+			By("delete PodSandbox")
+			Expect(rc.RemovePodSandbox(ctx, podID)).NotTo(HaveOccurred())
+		})
+
+		It("should terminate with a non-zero exit code and reason OOMKilled", func(ctx SpecContext) {
+			By("create a container that touches more memory than its limit")
+
+			containerName := "OOM-test-" + framework.NewUUID()
+			containerConfig := &runtimeapi.ContainerConfig{
+				Metadata: framework.BuildContainerMetadata(containerName, framework.DefaultAttempt),
+				Image:    &runtimeapi.ImageSpec{Image: framework.TestContext.TestImageList.DefaultTestContainerImage},
+				// Doubling a shell string copies it in user space into fresh
+				// pages: 2^27 bytes, far past the 16 MiB limit, bounded so a
+				// runtime that does not limit the memory still ends.
+				Command: []string{"sh", "-c", "x=a; i=0; while [ $i -lt 27 ]; do x=$x$x; i=$((i + 1)); done"},
+				Linux: &runtimeapi.LinuxContainerConfig{
+					Resources: &runtimeapi.LinuxContainerResources{MemoryLimitInBytes: 16 * 1024 * 1024},
+				},
+			}
+			containerID := framework.CreateContainer(ctx, rc, ic, containerConfig, podID, podConfig)
+
+			By("start container")
+			startContainer(ctx, rc, containerID)
+
+			By("container is stopped because of OOM")
+			Eventually(func() runtimeapi.ContainerState {
+				return getContainerStatus(ctx, rc, containerID).GetState()
+			}, time.Minute, time.Second*4).Should(Equal(runtimeapi.ContainerState_CONTAINER_EXITED))
+
+			state := getContainerStatus(ctx, rc, containerID)
+			Expect(state.GetReason()).To(Equal("OOMKilled"))
+
+			By("exit code is the program's own, non-zero")
+			Expect(state.GetExitCode()).NotTo(BeZero())
+		})
+	})
+})
