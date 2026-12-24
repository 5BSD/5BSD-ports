--- server/container_remove_test.go.orig
+++ server/container_remove_test.go
@@ -2,6 +2,7 @@
 
 import (
 	"context"
+	"errors"
 
 	. "github.com/onsi/ginkgo/v2"
 	. "github.com/onsi/gomega"
@@ -48,6 +49,50 @@
 			Expect(err).ToNot(HaveOccurred())
 		})
 
+		It("should succeed when canceled creation already removed the index entry", func() {
+			ctx := context.Background()
+			addContainerAndSandbox()
+			testContainer.SetState(&oci.ContainerState{
+				State: specs.State{Status: oci.ContainerStateStopped},
+			})
+			testSandbox.SetStopped(ctx, false)
+			Expect(testSandbox.GetContainer(ctx, testContainer.Name())).NotTo(BeNil())
+			runtimeServerMock.EXPECT().DeleteContainer(gomock.Any(), testContainer.ID()).
+				DoAndReturn(func(_ context.Context, id string) error {
+					// Deterministically interleave canceled-create cleanup after
+					// RemoveContainer has looked up the original container.
+					Expect(sut.CtrIDIndex().Delete(id)).To(Succeed())
+					return nil
+				})
+
+			_, err := sut.RemoveContainer(ctx, &types.RemoveContainerRequest{
+				ContainerId: testContainer.ID(),
+			})
+			Expect(err).NotTo(HaveOccurred())
+			Expect(testSandbox.GetContainer(ctx, testContainer.Name())).To(BeNil())
+		})
+
+		It("should preserve storage errors when the index entry is already absent", func() {
+			ctx := context.Background()
+			addContainerAndSandbox()
+			testContainer.SetState(&oci.ContainerState{
+				State: specs.State{Status: oci.ContainerStateStopped},
+			})
+			testSandbox.SetStopped(ctx, false)
+			storageErr := errors.New("storage deletion failure")
+			runtimeServerMock.EXPECT().DeleteContainer(gomock.Any(), testContainer.ID()).
+				DoAndReturn(func(_ context.Context, id string) error {
+					Expect(sut.CtrIDIndex().Delete(id)).To(Succeed())
+					return storageErr
+				})
+
+			_, err := sut.RemoveContainer(ctx, &types.RemoveContainerRequest{
+				ContainerId: testContainer.ID(),
+			})
+			Expect(errors.Is(err, storageErr)).To(BeTrue())
+			Expect(testSandbox.GetContainer(ctx, testContainer.Name())).NotTo(BeNil())
+		})
+
 		It("should succeed if container is not found", func() {
 			// Given
 			// When
