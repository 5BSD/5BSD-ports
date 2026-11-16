--- server/sandbox_status.go.orig
+++ server/sandbox_status.go
@@ -51,14 +51,15 @@
 	sandboxID := sb.ID()
 	resp := &types.PodSandboxStatusResponse{
 		Status: &types.PodSandboxStatus{
-			Id:          sandboxID,
-			CreatedAt:   sb.CreatedAt().UnixNano(),
-			Network:     &types.PodSandboxNetworkStatus{},
-			State:       rStatus,
-			Labels:      sb.Labels(),
-			Annotations: sb.Annotations(),
-			Metadata:    sb.Metadata(),
-			Linux:       linux,
+			Id:             sandboxID,
+			CreatedAt:      sb.CreatedAt().UnixNano(),
+			Network:        &types.PodSandboxNetworkStatus{},
+			State:          rStatus,
+			Labels:         sb.Labels(),
+			Annotations:    sb.Annotations(),
+			RuntimeHandler: sb.RuntimeHandler(),
+			Metadata:       sb.Metadata(),
+			Linux:          linux,
 		},
 		ContainersStatuses: containerStatuses,
 		Timestamp:          timestamp,
