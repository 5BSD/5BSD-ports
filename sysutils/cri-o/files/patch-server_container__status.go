--- server/container_status.go.orig
+++ server/container_status.go
@@ -78,7 +78,11 @@
 
 	containerSpec := c.Spec()
 	if containerSpec.Linux != nil {
-		resp.Status.Resources = c.GetResources()
+		resources, err := c.ResourceStatus()
+		if err != nil {
+			return nil, fmt.Errorf("read container resources: %w", err)
+		}
+		resp.Status.Resources = resources
 	}
 
 	cState := c.StateNoLock()
