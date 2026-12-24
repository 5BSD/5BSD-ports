--- server/container_create.go.orig
+++ server/container_create.go
@@ -410,1 +410,5 @@
+	if err := validatePlatformResourceCreate(req.GetConfig()); err != nil {
+		return nil, err
+	}
+
 	log.Infof(ctx, "Creating container: %s", oci.LabelsToDescription(req.GetConfig().GetLabels()))
@@ -653,1 +657,4 @@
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
