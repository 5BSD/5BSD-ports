--- server/container_remove.go.orig
+++ server/container_remove.go
@@ -85,7 +85,12 @@
 	s.removeContainer(ctx, c)
 
 	if err := s.ContainerServer.CtrIDIndex().Delete(c.ID()); err != nil {
-		return fmt.Errorf("failed to delete container %s in pod sandbox %s from index: %w", c.Name(), sb.ID(), err)
+		// Canceled creation can clean up the index while sandbox removal
+		// deletes storage. Confirm absence without relying on Delete's
+		// untyped error text; preserve errors for any other index state.
+		if _, lookupErr := s.ContainerServer.CtrIDIndex().Get(c.ID()); !errors.Is(lookupErr, truncindex.ErrNotExist) {
+			return fmt.Errorf("failed to delete container %s in pod sandbox %s from index: %w", c.Name(), sb.ID(), err)
+		}
 	}
 
 	sb.RemoveContainer(ctx, c)
