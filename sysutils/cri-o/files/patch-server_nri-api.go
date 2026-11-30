--- server/nri-api.go.orig
+++ server/nri-api.go
@@ -455,7 +455,7 @@
 	}
 
 	resources := u.GetLinux().GetResources().ToOCI()
-	if err = a.cri.ContainerServer.Runtime().UpdateContainer(ctx, ctr, resources); err != nil {
+	if err = a.cri.updateContainerResourceState(ctx, ctr, resources); err != nil {
 		log.Errorf(ctx, "Failed to update CRI container %q: %v", u.GetContainerId(), err)
 
 		if u.GetIgnoreFailure() {
@@ -464,8 +464,6 @@
 
 		return fmt.Errorf("failed to update CRI container %q: %w", u.GetContainerId(), err)
 	}
-
-	a.cri.UpdateContainerLinuxResources(ctr, resources)
 
 	return nil
 }
