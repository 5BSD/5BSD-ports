--- internal/oci/runtime_oci.go.orig
+++ internal/oci/runtime_oci.go
@@ -123,6 +123,10 @@
 		return nil
 	}
 
+	if err := r.validatePlatformResourceLimits(ctx, c); err != nil {
+		return err
+	}
+
 	// Get the container create timeout for this runtime handler
 	timeout := time.Duration(r.handler.ContainerCreateTimeout) * time.Second
 
@@ -928,6 +932,12 @@
 		return fmt.Errorf("updating resources for container %q failed: %v %v: %w", c.ID(), stderr.String(), stdout.String(), err)
 	}
 
+	// Keep successful CPU placement available after the jail has exited.
+	// The runtime operation and this save share c.opLock, serializing updates.
+	if err := c.persistPlatformResourceUpdate(res); err != nil {
+		return fmt.Errorf("runtime updated resources for container %q but saving configuration failed: %w", c.ID(), err)
+	}
+
 	return nil
 }
 
@@ -945,7 +955,10 @@
 
 	// The initial container process either doesn't exist, or isn't ours.
 	if err := c.Living(); err != nil {
-		c.state.Finished = time.Now()
+		// Stop is idempotent: preserve an already observed termination time.
+		if c.state.Finished.IsZero() {
+			c.state.Finished = time.Now()
+		}
 
 		return nil
 	}
