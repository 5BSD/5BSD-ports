--- pkg/kubelet/cm/devicemanager/manager_test.go.orig
+++ pkg/kubelet/cm/devicemanager/manager_test.go
@@ -273,0 +274,8 @@
+
+	require.Eventually(t, func() bool {
+		capacity, allocatable, _ := m.GetCapacity()
+		capacityQuantity, capacityOK := capacity[v1.ResourceName(testResourceName)]
+		allocatableQuantity, allocatableOK := allocatable[v1.ResourceName(testResourceName)]
+		return capacityOK && allocatableOK &&
+			capacityQuantity.Value() == 1 && allocatableQuantity.Value() == 1
+	}, 5*time.Second, 10*time.Millisecond)
