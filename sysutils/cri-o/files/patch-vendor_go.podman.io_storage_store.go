--- vendor/go.podman.io/storage/store.go
+++ vendor/go.podman.io/storage/store.go
@@ -2646,9 +2646,11 @@
 	}()
 	return s.writeToAllStores(func(rlstore rwLayerStore) error {
 		if rlstore.Exists(id) {
-			if l, err := rlstore.Get(id); err != nil {
-				id = l.ID
+			l, err := rlstore.Get(id)
+			if err != nil {
+				return err
 			}
+			id = l.ID
 			layers, err := rlstore.Layers()
 			if err != nil {
 				return err
