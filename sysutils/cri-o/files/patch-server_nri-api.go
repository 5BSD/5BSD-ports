--- server/nri-api.go.orig
+++ server/nri-api.go
@@ -454,8 +454,17 @@
 		return nil
 	}
 
+	if runtime.GOOS == "freebsd" {
+		if err = validateFreeBSDNRIResources(u.GetLinux().GetResources()); err != nil {
+			log.Errorf(ctx, "Failed to validate NRI resource update for CRI container %q: %v", u.GetContainerId(), err)
+			if u.GetIgnoreFailure() {
+				return nil
+			}
+			return fmt.Errorf("failed to validate NRI resource update for CRI container %q: %w", u.GetContainerId(), err)
+		}
+	}
 	resources := u.GetLinux().GetResources().ToOCI()
-	if err = a.cri.ContainerServer.Runtime().UpdateContainer(ctx, ctr, resources); err != nil {
+	if err = a.cri.updateContainerResourceState(ctx, ctr, resources); err != nil {
 		log.Errorf(ctx, "Failed to update CRI container %q: %v", u.GetContainerId(), err)
 
 		if u.GetIgnoreFailure() {
@@ -467,7 +476,5 @@
 		return fmt.Errorf("failed to update CRI container %q: %w", u.GetContainerId(), err)
 	}
-
-	a.cri.UpdateContainerLinuxResources(ctr, resources)
 
 	return nil
 }
