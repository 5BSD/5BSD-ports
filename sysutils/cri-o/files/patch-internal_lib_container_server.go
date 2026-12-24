--- internal/lib/container_server.go.orig
+++ internal/lib/container_server.go
@@ -895,7 +895,7 @@
 }
 
 func (c *ContainerServer) UpdateContainerLinuxResources(ctr *oci.Container, resources *rspec.LinuxResources) {
-	updatedSpec := ctr.Spec()
+	updatedSpec := isolateResourceUpdateSpec(ctr.Spec())
 	if updatedSpec.Linux == nil {
 		updatedSpec.Linux = &rspec.Linux{}
 	}
