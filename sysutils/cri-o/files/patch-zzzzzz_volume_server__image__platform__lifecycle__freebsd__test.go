--- server/image_platform_lifecycle_freebsd_test.go
+++ server/image_platform_lifecycle_freebsd_test.go
@@ -4,6 +4,7 @@
 	"context"
 	"encoding/json"
 	"errors"
+	"fmt"
 	"github.com/cri-o/cri-o/internal/oci"
 	"github.com/cri-o/cri-o/internal/storage"
 	"github.com/cri-o/cri-o/internal/storage/references"
@@ -53,6 +54,7 @@
 		Expect(testSandbox).NotTo(BeNil())
 	}
 	It("starts a persisted Linux sandbox only after verifying its persisted image and policy", func() {
+		sut.SetLifecyclePodEventsForTest(false) // Keep this test focused on policy and the start/state-write path.
 		loadBoundSandbox()
 		id, err := storage.ParseStorageImageIDFromOutOfProcessData(strings.Repeat("4", 64))
 		Expect(err).NotTo(HaveOccurred())
@@ -138,6 +140,7 @@
 		Expect(err).To(MatchError(ContainSubstring("does not satisfy required linux/")))
 	})
 	It("rejects native digest at actual CreateContainer without storage creation", func() {
+		sut.SetLifecycleCheckpointForTest(false) // Test the image policy path without checkpoint discovery.
 		loadBoundSandbox()
 		id, err := storage.ParseStorageImageIDFromOutOfProcessData(strings.Repeat("3", 64))
 		Expect(err).NotTo(HaveOccurred())
@@ -153,6 +156,33 @@
 		Expect(response).To(BeNil())
 		Expect(err).To(MatchError(ContainSubstring("image volumes unsupported")))
 	})
+	for _, checkpoint := range []bool{false, true} {
+		checkpoint := checkpoint
+		It(fmt.Sprintf("rejects restricted image volumes before lookup with checkpoint=%t", checkpoint), func() {
+			sut.SetLifecycleCheckpointForTest(checkpoint)
+			Expect(sut.LifecycleCheckpointForTest()).To(Equal(checkpoint))
+			loadBoundSandbox()
+			response, err := sut.CreateContainer(context.Background(), &types.CreateContainerRequest{PodSandboxId: testSandbox.ID(), SandboxConfig: &types.PodSandboxConfig{Metadata: &types.PodSandboxMetadata{}}, Config: &types.ContainerConfig{Metadata: &types.ContainerMetadata{Name: "volume"}, Image: &types.ImageSpec{Image: "unread"}, Mounts: []*types.Mount{{Image: &types.ImageSpec{Image: "unread-volume"}}}}})
+			Expect(response).To(BeNil())
+			Expect(err).To(MatchError(ContainSubstring("image volumes unsupported")))
+		})
+	}
+	for _, checkpoint := range []bool{false, true} {
+		checkpoint := checkpoint
+		It(fmt.Sprintf("default handler retains image lookup with image volumes checkpoint=%t", checkpoint), func() {
+			sut.SetLifecycleCheckpointForTest(checkpoint)
+			Expect(sut.LifecycleCheckpointForTest()).To(Equal(checkpoint))
+			addContainerAndSandbox()
+			id, err := storage.ParseStorageImageIDFromOutOfProcessData(strings.Repeat("8", 64))
+			Expect(err).NotTo(HaveOccurred())
+			lookupErr := errors.New("checkpoint lookup reached")
+			imageServerMock.EXPECT().HeuristicallyTryResolvingStringAsIDPrefix("checkpoint-probe").Return(&id)
+			imageServerMock.EXPECT().ImageStatusByID(gomock.Any(), id).Return(nil, lookupErr)
+			response, err := sut.CreateContainer(context.Background(), &types.CreateContainerRequest{PodSandboxId: testSandbox.ID(), SandboxConfig: &types.PodSandboxConfig{Metadata: &types.PodSandboxMetadata{}}, Config: &types.ContainerConfig{Metadata: &types.ContainerMetadata{Name: "default"}, Image: &types.ImageSpec{Image: "checkpoint-probe"}, Mounts: []*types.Mount{{Image: &types.ImageSpec{Image: "volume"}}}}})
+			Expect(response).To(BeNil())
+			Expect(err).To(MatchError(ContainSubstring(lookupErr.Error())))
+		})
+	}
 	It("passes native pause through actual RunPodSandbox infrastructure storage path", func() {
 		reached := errors.New("native pause accepted; stop before runtime mutation")
 		runtimeServerMock.EXPECT().CreatePodSandbox(gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any(), gomock.Any()).Return(storage.ContainerInfo{Dir: t.MustTempDir("pause-dir"), RunDir: t.MustTempDir("pause-run"), Config: &specs.Image{Platform: specs.Platform{OS: "freebsd", Architecture: runtime.GOARCH}, Config: specs.ImageConfig{Entrypoint: []string{"/pause"}}}}, nil)
