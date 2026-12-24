--- server/container_status.go
+++ server/container_status.go
@@ -78,7 +78,11 @@
 
 	containerSpec := c.Spec()
 	if containerSpec.Linux != nil {
-		resp.Status.Resources = c.GetResources()
+		resources, err := s.ContainerServer.Runtime().ContainerResourceStatus(c)
+		if err != nil {
+			return nil, fmt.Errorf("read container resources: %w", err)
+		}
+		resp.Status.Resources = resources
 	}
 
 	cState := c.StateNoLock()
