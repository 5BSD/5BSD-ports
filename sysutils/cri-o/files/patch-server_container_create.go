--- server/container_create.go.orig
+++ server/container_create.go
@@ -653,1 +653,4 @@
+	if err := validatePlatformSecurityContext(containerConfig); err != nil {
+		return nil, err
+	}
 	securityContext := setContainerConfigSecurityContext(containerConfig)
@@ -943,3 +943,7 @@
 	}
 
+	if err := applyPlatformResourceLimits(specgen, containerConfig); err != nil {
+		return nil, err
+	}
+
 	saveOptions := generate.ExportOptions{}
