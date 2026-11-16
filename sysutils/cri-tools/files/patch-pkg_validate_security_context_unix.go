--- /dev/null
+++ pkg/validate/security_context_unix.go
@@ -0,0 +1,560 @@
+//go:build linux || freebsd
+
+/*
+Copyright 2017 The Kubernetes Authors.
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
+	"context"
+	"fmt"
+	"os"
+	"slices"
+	"strings"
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
+const noNewPrivsImage string = framework.DefaultRegistryE2ETestImagesPrefix + "nonewprivs:1.3"
+
+var _ = framework.KubeDescribe("Security Context", func() {
+	f := framework.NewDefaultCRIFramework()
+
+	var (
+		rc               internalapi.RuntimeService
+		ic               internalapi.ImageManagerService
+		podID, podLogDir string
+		podConfig        *runtimeapi.PodSandboxConfig
+	)
+
+	BeforeEach(func() {
+		rc = f.CRIClient.CRIRuntimeClient
+		ic = f.CRIClient.CRIImageClient
+	})
+	AfterEach(func(ctx SpecContext) {
+		if podID != "" {
+			By("stop PodSandbox")
+			Expect(rc.StopPodSandbox(ctx, podID)).NotTo(HaveOccurred())
+			By("delete PodSandbox")
+			Expect(rc.RemovePodSandbox(ctx, podID)).NotTo(HaveOccurred())
+		}
+
+		if podLogDir != "" {
+			os.RemoveAll(podLogDir)
+		}
+	})
+	Context("SupplementalGroupsPolicy", func() {
+		BeforeEach(func(ctx SpecContext) {
+			By("skip if the runtime does not support SupplementalGroupsPolicy")
+
+			statusResponse, err := rc.Status(ctx, false)
+			Expect(err).NotTo(HaveOccurred())
+
+			if statusResponse.GetFeatures() == nil || !statusResponse.GetFeatures().GetSupplementalGroupsPolicy() {
+				Skip("The runtime does not support SupplementalGroupsPolicy feature")
+			}
+		})
+
+		When("SupplementalGroupsPolicy=Merge (Default)", func() {
+			It("if the container's primary UID belongs to some groups in the image, runtime should add SupplementalGroups to them", func(ctx SpecContext) {
+				By("create pod")
+
+				podID, podConfig, podLogDir = createPodSandboxWithLogDirectory(ctx, rc)
+
+				By("create container for security context SupplementalGroups")
+
+				supplementalGroup := int64(1234)
+				containerName := "container-with-SupplementalGroupsPolicyMerge-" + framework.NewUUID()
+				logPath := containerName + ".log"
+				containerConfig := &runtimeapi.ContainerConfig{
+					Metadata: framework.BuildContainerMetadata(containerName, framework.DefaultAttempt),
+					Image:    &runtimeapi.ImageSpec{Image: testImagePreDefinedGroup},
+					Command:  []string{"sh", "-c", "id -G; sleep infinity"},
+					Linux: &runtimeapi.LinuxContainerConfig{
+						SecurityContext: &runtimeapi.LinuxContainerSecurityContext{
+							RunAsUser:          &runtimeapi.Int64Value{Value: imagePredefinedGroupUID},
+							SupplementalGroups: []int64{supplementalGroup},
+						},
+					},
+					LogPath: logPath,
+				}
+				containerID := framework.CreateContainer(ctx, rc, ic, containerConfig, podID, podConfig)
+
+				By("start container")
+				startContainer(ctx, rc, containerID)
+
+				Eventually(func(g Gomega) {
+					containerStatus := getContainerStatus(ctx, rc, containerID)
+					g.Expect(containerStatus.GetState()).To(Equal(runtimeapi.ContainerState_CONTAINER_RUNNING))
+					// In testImagePreDefinedGroup,
+					// - its default user is default-user(uid=1000)
+					// - default-user belongs to group-defined-in-image(gid=50000) in /etc/group
+					// And, SupplementalGroupsPolicy is Merge(default)
+					//
+					// Thus, firstly attached process identity of the first container processes should be
+					// - uid: 1000 (RunAsUser)
+					// - gid: 1000 (default group for uid=1000)
+					// - supplementary groups
+					//   - 1000: self
+					//   - 1234: SupplementalGroups
+					//   - 50000: groups defined in the container image (/etc/group)
+					if containerStatus.GetUser() != nil && containerStatus.GetUser().GetLinux() != nil {
+						slices.Sort(containerStatus.GetUser().GetLinux().GetSupplementalGroups())
+					}
+
+					g.Expect(containerStatus.GetUser()).To(BeEquivalentTo(&runtimeapi.ContainerUser{
+						Linux: &runtimeapi.LinuxContainerUser{
+							Uid:                imagePredefinedGroupUID,
+							Gid:                imagePredefinedGroupUID,
+							SupplementalGroups: []int64{imagePredefinedGroupUID, supplementalGroup, imagePredefinedGroupGID},
+						},
+					}))
+					g.Expect(parseLogLine(ctx, podConfig, logPath)).NotTo(BeEmpty())
+				}, time.Minute, time.Second*4).Should(Succeed())
+
+				// $ id -G
+				// 1000 1234 50000
+				expectedOutput := fmt.Sprintf("%d %d %d\n", imagePredefinedGroupUID, supplementalGroup, imagePredefinedGroupGID)
+
+				By("verify groups for the first process of the container")
+				verifyLogContents(ctx, podConfig, logPath, expectedOutput, stdoutType)
+
+				By("verify groups for 'exec'-ed process of container")
+
+				command := []string{"id", "-G"}
+				o := execSyncContainer(ctx, rc, containerID, command)
+				Expect(o).To(BeEquivalentTo(expectedOutput))
+			})
+		})
+		When("SupplementalGroupsPolicy=Strict", func() {
+			It("even if the container's primary UID belongs to some groups in the image, runtime should not add SupplementalGroups to them", func(ctx SpecContext) {
+				By("create pod")
+
+				podID, podConfig, podLogDir = createPodSandboxWithLogDirectory(ctx, rc)
+
+				By("create container for security context SupplementalGroups")
+
+				supplementalGroup := int64(1234)
+				containerName := "container-with-SupplementalGroupsPolicyMerge-" + framework.NewUUID()
+				logPath := containerName + ".log"
+				containerConfig := &runtimeapi.ContainerConfig{
+					Metadata: framework.BuildContainerMetadata(containerName, framework.DefaultAttempt),
+					Image:    &runtimeapi.ImageSpec{Image: testImagePreDefinedGroup},
+					Command:  []string{"sh", "-c", "id -G; sleep infinity"},
+					Linux: &runtimeapi.LinuxContainerConfig{
+						SecurityContext: &runtimeapi.LinuxContainerSecurityContext{
+							RunAsUser:                &runtimeapi.Int64Value{Value: imagePredefinedGroupUID},
+							SupplementalGroups:       []int64{supplementalGroup},
+							SupplementalGroupsPolicy: runtimeapi.SupplementalGroupsPolicy_Strict,
+						},
+					},
+					LogPath: logPath,
+				}
+				containerID := framework.CreateContainer(ctx, rc, ic, containerConfig, podID, podConfig)
+
+				By("start container")
+				startContainer(ctx, rc, containerID)
+
+				Eventually(func(g Gomega) {
+					containerStatus := getContainerStatus(ctx, rc, containerID)
+					g.Expect(containerStatus.GetState()).To(Equal(runtimeapi.ContainerState_CONTAINER_RUNNING))
+					// In testImagePreDefinedGroup,
+					// - its default user is default-user(uid=1000)
+					// - default-user belongs to group-defined-in-image(gid=50000) in /etc/group
+					// And, SupplementalGroupsPolicy is Strict
+					//
+					// Thus, firstly attached process identity of the first container processes should be
+					// (5000(defined in /etc/group) is not appended to supplementary groups)
+					// - uid: 1000 (RunAsUser)
+					// - gid: 1000 (default group for uid=1000)
+					// - supplementary groups
+					//   - 1000: self
+					//   - 1234: SupplementalGroups
+					if containerStatus.GetUser() != nil && containerStatus.GetUser().GetLinux() != nil {
+						slices.Sort(containerStatus.GetUser().GetLinux().GetSupplementalGroups())
+					}
+
+					g.Expect(containerStatus.GetUser()).To(BeEquivalentTo(&runtimeapi.ContainerUser{
+						Linux: &runtimeapi.LinuxContainerUser{
+							Uid:                imagePredefinedGroupUID,
+							Gid:                imagePredefinedGroupUID,
+							SupplementalGroups: []int64{imagePredefinedGroupUID, supplementalGroup},
+						},
+					}))
+					g.Expect(parseLogLine(ctx, podConfig, logPath)).NotTo(BeEmpty())
+				}, time.Minute, time.Second*4).Should(Succeed())
+
+				// $ id -G
+				// 1000 1234
+				expectedOutput := fmt.Sprintf("%d %d\n", imagePredefinedGroupUID, supplementalGroup)
+
+				By("verify groups for the first process of the container")
+				verifyLogContents(ctx, podConfig, logPath, expectedOutput, stdoutType)
+
+				By("verify groups for 'exec'-ed process of container")
+
+				command := []string{"id", "-G"}
+				o := execSyncContainer(ctx, rc, containerID, command)
+				Expect(o).To(BeEquivalentTo(expectedOutput))
+			})
+		})
+	})
+
+	Context("bucket", func() {
+		It("runtime should support SupplementalGroups", func(ctx SpecContext) {
+			By("create pod")
+
+			podID, podConfig = framework.CreatePodSandboxForContainer(ctx, rc)
+
+			supplementalGroups := []int64{1234, 5678}
+
+			By("create container for security context SupplementalGroups")
+
+			containerName := "container-with-SupplementalGroups-test-" + framework.NewUUID()
+			containerConfig := &runtimeapi.ContainerConfig{
+				Metadata: framework.BuildContainerMetadata(containerName, framework.DefaultAttempt),
+				Image:    &runtimeapi.ImageSpec{Image: framework.TestContext.TestImageList.DefaultTestContainerImage},
+				Command:  pauseCmd,
+				Linux: &runtimeapi.LinuxContainerConfig{
+					SecurityContext: &runtimeapi.LinuxContainerSecurityContext{
+						SupplementalGroups: supplementalGroups,
+					},
+				},
+			}
+			containerID := framework.CreateContainer(ctx, rc, ic, containerConfig, podID, podConfig)
+
+			By("start container")
+			startContainer(ctx, rc, containerID)
+			Eventually(func() runtimeapi.ContainerState {
+				return getContainerStatus(ctx, rc, containerID).GetState()
+			}, time.Minute, time.Second*4).Should(Equal(runtimeapi.ContainerState_CONTAINER_RUNNING))
+
+			By("verify SupplementalGroups for container")
+
+			command := []string{"id", "-G"}
+			o := execSyncContainer(ctx, rc, containerID, command)
+			groups := strings.Split(strings.TrimSpace(o), " ")
+			Expect(groups).To(ContainElement("1234"))
+			Expect(groups).To(ContainElement("5678"))
+		})
+
+		It("runtime should support RunAsUser", func(ctx SpecContext) {
+			By("create pod")
+
+			podID, podConfig = framework.CreatePodSandboxForContainer(ctx, rc)
+
+			By("create container for security context RunAsUser")
+
+			containerID, expectedLogMessage := createRunAsUserContainer(ctx, rc, ic, podID, podConfig, "container-with-RunAsUser-test-")
+
+			By("start container")
+			startContainer(ctx, rc, containerID)
+			Eventually(func() runtimeapi.ContainerState {
+				return getContainerStatus(ctx, rc, containerID).GetState()
+			}, time.Minute, time.Second*4).Should(Equal(runtimeapi.ContainerState_CONTAINER_RUNNING))
+
+			By("verify RunAsUser for container")
+
+			command := []string{"id", "-u"}
+			verifyExecSyncOutput(ctx, rc, containerID, command, expectedLogMessage)
+		})
+
+		It("runtime should support RunAsUserName", func(ctx SpecContext) {
+			By("create pod")
+
+			podID, podConfig = framework.CreatePodSandboxForContainer(ctx, rc)
+
+			By("create container for security context RunAsUser")
+
+			containerID, expectedLogMessage := createRunAsUserNameContainer(ctx, rc, ic, podID, podConfig, "container-with-RunAsUserName-test-")
+
+			By("start container")
+			startContainer(ctx, rc, containerID)
+			Eventually(func() runtimeapi.ContainerState {
+				return getContainerStatus(ctx, rc, containerID).GetState()
+			}, time.Minute, time.Second*4).Should(Equal(runtimeapi.ContainerState_CONTAINER_RUNNING))
+
+			By("verify RunAsUserName for container")
+
+			command := []string{"id", "-nu"}
+			verifyExecSyncOutput(ctx, rc, containerID, command, expectedLogMessage)
+		})
+
+		It("runtime should support RunAsGroup", func(ctx SpecContext) {
+			By("create pod")
+
+			podID, podConfig, podLogDir = createPodSandboxWithLogDirectory(ctx, rc)
+
+			By("create container for security context RunAsGroup")
+
+			containerName := "container-with-RunAsGroup-test-" + framework.NewUUID()
+			containerID, expectedLogMessage := createRunAsGroupContainer(ctx, rc, ic, podID, podConfig, containerName)
+
+			By("start container")
+			startContainer(ctx, rc, containerID)
+			Eventually(func() runtimeapi.ContainerState {
+				return getContainerStatus(ctx, rc, containerID).GetState()
+			}, time.Minute, time.Second*4).Should(Equal(runtimeapi.ContainerState_CONTAINER_EXITED))
+
+			By("verify RunAsGroup for container")
+			matchContainerOutput(ctx, podConfig, containerName, expectedLogMessage)
+		})
+
+		It("runtime should return error if RunAsGroup is set without RunAsUser", func(ctx SpecContext) {
+			By("create pod")
+
+			podID, podConfig = framework.CreatePodSandboxForContainer(ctx, rc)
+
+			By("create container with invalid RunAsGroup")
+
+			containerName := "container-with-RunAsGroup-without-RunAsUser-test-" + framework.NewUUID()
+			createInvalidRunAsGroupContainer(ctx, rc, ic, podID, podConfig, containerName)
+		})
+
+		It("runtime should support that ReadOnlyRootfs is false", func(ctx SpecContext) {
+			By("create pod with log")
+
+			podID, podConfig, podLogDir = createPodSandboxWithLogDirectory(ctx, rc)
+
+			By("create container with ReadOnlyRootfs_false")
+
+			readOnlyRootfs := false
+			containerID, logPath := createReadOnlyRootfsContainer(ctx, rc, ic, podID, podConfig, "container-with-ReadOnlyRootfs-false-test-", readOnlyRootfs)
+
+			By("start container")
+			startContainer(ctx, rc, containerID)
+			Eventually(func() runtimeapi.ContainerState {
+				return getContainerStatus(ctx, rc, containerID).GetState()
+			}, time.Minute, time.Second*4).Should(Equal(runtimeapi.ContainerState_CONTAINER_EXITED))
+
+			By("Check whether rootfs is writable")
+			checkRootfs(ctx, podConfig, logPath, readOnlyRootfs)
+		})
+
+		It("runtime should support that ReadOnlyRootfs is true", func(ctx SpecContext) {
+			By("create pod with log")
+
+			podID, podConfig, podLogDir = createPodSandboxWithLogDirectory(ctx, rc)
+
+			By("create container with ReadOnlyRootfs_true")
+
+			readOnlyRootfs := true
+			containerID, logPath := createReadOnlyRootfsContainer(ctx, rc, ic, podID, podConfig, "container-with-ReadOnlyRootfs-true-test-", readOnlyRootfs)
+
+			By("start container")
+			startContainer(ctx, rc, containerID)
+			Eventually(func() runtimeapi.ContainerState {
+				return getContainerStatus(ctx, rc, containerID).GetState()
+			}, time.Minute, time.Second*4).Should(Equal(runtimeapi.ContainerState_CONTAINER_EXITED))
+
+			By("Check whether rootfs is read-only")
+			checkRootfs(ctx, podConfig, logPath, readOnlyRootfs)
+		})
+	})
+	Context("NoNewPrivs", func() {
+		BeforeEach(func(ctx SpecContext) {
+			podID, podConfig, podLogDir = createPodSandboxWithLogDirectory(ctx, rc)
+		})
+
+		createContainerWithNoNewPrivs := func(ctx context.Context, name string, noNewPrivs bool, uid int64) string {
+			By("create container " + name)
+			containerConfig := &runtimeapi.ContainerConfig{
+				Metadata: framework.BuildContainerMetadata(name, framework.DefaultAttempt),
+				Image:    &runtimeapi.ImageSpec{Image: noNewPrivsImage},
+				Linux: &runtimeapi.LinuxContainerConfig{
+					SecurityContext: &runtimeapi.LinuxContainerSecurityContext{
+						NoNewPrivs: noNewPrivs,
+						RunAsUser: &runtimeapi.Int64Value{
+							Value: uid,
+						},
+					},
+				},
+				LogPath: name + ".log",
+			}
+			containerID := framework.CreateContainer(ctx, rc, ic, containerConfig, podID, podConfig)
+
+			// wait container started and check the status.
+			startContainer(ctx, rc, containerID)
+			Eventually(func() runtimeapi.ContainerState {
+				return getContainerStatus(ctx, rc, containerID).GetState()
+			}, time.Minute, time.Second*4).Should(Equal(runtimeapi.ContainerState_CONTAINER_EXITED))
+
+			return containerID
+		}
+
+		It("should not allow privilege escalation when true", func(ctx SpecContext) {
+			containerName := "alpine-nnp-true-" + framework.NewUUID()
+			createContainerWithNoNewPrivs(ctx, containerName, true, 1000)
+			matchContainerOutput(ctx, podConfig, containerName, "Effective uid: 1000\n")
+		})
+
+		It("should allow privilege escalation when false", func(ctx SpecContext) {
+			containerName := "alpine-nnp-false-" + framework.NewUUID()
+			createContainerWithNoNewPrivs(ctx, containerName, false, 1000)
+			matchContainerOutput(ctx, podConfig, containerName, "Effective uid: 0\n")
+		})
+	})
+
+})
+
+// matchContainerOutput matches log line in container logs.
+func matchContainerOutput(ctx context.Context, podConfig *runtimeapi.PodSandboxConfig, name, output string) {
+	By("check container output")
+	verifyLogContents(ctx, podConfig, name+".log", output, stdoutType)
+}
+
+// createRunAsUserContainer creates the container with specified RunAsUser in ContainerConfig.
+func createRunAsUserContainer(ctx context.Context, rc internalapi.RuntimeService, ic internalapi.ImageManagerService, podID string, podConfig *runtimeapi.PodSandboxConfig, prefix string) (containerID, expectedLogMessage string) {
+	By("create RunAsUser container")
+
+	var uidV runtimeapi.Int64Value
+
+	uidV.Value = 1001
+	expectedLogMessage = "1001\n"
+
+	By("create a container with RunAsUser")
+
+	containerName := prefix + framework.NewUUID()
+	containerConfig := &runtimeapi.ContainerConfig{
+		Metadata: framework.BuildContainerMetadata(containerName, framework.DefaultAttempt),
+		Image:    &runtimeapi.ImageSpec{Image: framework.TestContext.TestImageList.DefaultTestContainerImage},
+		Command:  pauseCmd,
+		Linux: &runtimeapi.LinuxContainerConfig{
+			SecurityContext: &runtimeapi.LinuxContainerSecurityContext{
+				RunAsUser: &uidV,
+			},
+		},
+	}
+
+	return framework.CreateContainer(ctx, rc, ic, containerConfig, podID, podConfig), expectedLogMessage
+}
+
+// createRunAsUserNameContainer creates the container with specified RunAsUserName in ContainerConfig.
+func createRunAsUserNameContainer(ctx context.Context, rc internalapi.RuntimeService, ic internalapi.ImageManagerService, podID string, podConfig *runtimeapi.PodSandboxConfig, prefix string) (containerID, expectedLogMessage string) {
+	By("create RunAsUserName container")
+
+	userName := "nobody"
+	expectedLogMessage = userName + "\n"
+
+	By("create a container with RunAsUserName")
+
+	containerName := prefix + framework.NewUUID()
+	containerConfig := &runtimeapi.ContainerConfig{
+		Metadata: framework.BuildContainerMetadata(containerName, framework.DefaultAttempt),
+		Image:    &runtimeapi.ImageSpec{Image: framework.TestContext.TestImageList.DefaultTestContainerImage},
+		Command:  pauseCmd,
+		Linux: &runtimeapi.LinuxContainerConfig{
+			SecurityContext: &runtimeapi.LinuxContainerSecurityContext{
+				RunAsUsername: userName,
+			},
+		},
+	}
+
+	return framework.CreateContainer(ctx, rc, ic, containerConfig, podID, podConfig), expectedLogMessage
+}
+
+// createRunAsGroupContainer creates the container with specified RunAsGroup in ContainerConfig.
+func createRunAsGroupContainer(ctx context.Context, rc internalapi.RuntimeService, ic internalapi.ImageManagerService, podID string, podConfig *runtimeapi.PodSandboxConfig, containerName string) (containerID, expectedLogMessage string) {
+	By("create RunAsGroup container")
+
+	var uidV, gidV runtimeapi.Int64Value
+
+	uidV.Value = 1001
+	gidV.Value = 1002
+	expectedLogMessage = "1001:1002\n"
+
+	By("create a container with RunAsUser and RunAsGroup")
+
+	containerConfig := &runtimeapi.ContainerConfig{
+		Metadata: framework.BuildContainerMetadata(containerName, framework.DefaultAttempt),
+		Image:    &runtimeapi.ImageSpec{Image: framework.TestContext.TestImageList.DefaultTestContainerImage},
+		Command:  []string{"sh", "-c", "echo $(id -u):$(id -g)"},
+		Linux: &runtimeapi.LinuxContainerConfig{
+			SecurityContext: &runtimeapi.LinuxContainerSecurityContext{
+				RunAsUser:  &uidV,
+				RunAsGroup: &gidV,
+			},
+		},
+		LogPath: containerName + ".log",
+	}
+
+	return framework.CreateContainer(ctx, rc, ic, containerConfig, podID, podConfig), expectedLogMessage
+}
+
+// createInvalidRunAsGroupContainer creates the container with specified RunAsGroup without
+// RunAsUser specified in ContainerConfig.
+func createInvalidRunAsGroupContainer(ctx context.Context, rc internalapi.RuntimeService, ic internalapi.ImageManagerService, podID string, podConfig *runtimeapi.PodSandboxConfig, containerName string) {
+	By("create invalid RunAsGroup container")
+
+	var gidV runtimeapi.Int64Value
+
+	gidV.Value = 1002
+
+	By("create a container with RunAsGroup without RunAsUser")
+
+	containerConfig := &runtimeapi.ContainerConfig{
+		Metadata: framework.BuildContainerMetadata(containerName, framework.DefaultAttempt),
+		Image:    &runtimeapi.ImageSpec{Image: framework.TestContext.TestImageList.DefaultTestContainerImage},
+		Command:  []string{"sh", "-c", "echo $(id -u):$(id -g)"},
+		Linux: &runtimeapi.LinuxContainerConfig{
+			SecurityContext: &runtimeapi.LinuxContainerSecurityContext{
+				RunAsGroup: &gidV,
+			},
+		},
+	}
+	_, err := framework.CreateContainerWithError(ctx, rc, ic, containerConfig, podID, podConfig)
+	Expect(err).To(HaveOccurred())
+}
+
+// createReadOnlyRootfsContainer creates the container with specified ReadOnlyRootfs in ContainerConfig.
+func createReadOnlyRootfsContainer(ctx context.Context, rc internalapi.RuntimeService, ic internalapi.ImageManagerService, podID string, podConfig *runtimeapi.PodSandboxConfig, prefix string, readonly bool) (containerID, logPath string) {
+	By("create ReadOnlyRootfs container")
+
+	containerName := prefix + framework.NewUUID()
+	path := containerName + ".log"
+	containerConfig := &runtimeapi.ContainerConfig{
+		Metadata: framework.BuildContainerMetadata(containerName, framework.DefaultAttempt),
+		Image:    &runtimeapi.ImageSpec{Image: framework.TestContext.TestImageList.DefaultTestContainerImage},
+		Command:  []string{"sh", "-c", "touch test.go && [ -f test.go ] && echo 'Found'"},
+		Linux: &runtimeapi.LinuxContainerConfig{
+			SecurityContext: &runtimeapi.LinuxContainerSecurityContext{
+				ReadonlyRootfs: readonly,
+			},
+		},
+		LogPath: path,
+	}
+
+	return framework.CreateContainer(ctx, rc, ic, containerConfig, podID, podConfig), containerConfig.GetLogPath()
+}
+
+// checkRootfs checks whether the rootfs parameter of the ContainerConfig is working properly.
+func checkRootfs(ctx context.Context, podConfig *runtimeapi.PodSandboxConfig, logpath string, readOnlyRootfs bool) {
+	if readOnlyRootfs {
+		failLog := "touch: test.go: Read-only file system"
+		expectedLogMessage := failLog + "\n"
+		verifyLogContents(ctx, podConfig, logpath, expectedLogMessage, stderrType)
+	} else {
+		successLog := "Found"
+		expectedLogMessage := successLog + "\n"
+		verifyLogContents(ctx, podConfig, logpath, expectedLogMessage, stdoutType)
+	}
+}
