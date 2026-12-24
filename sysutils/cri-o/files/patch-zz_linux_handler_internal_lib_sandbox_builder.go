--- internal/lib/sandbox/builder.go.orig
+++ internal/lib/sandbox/builder.go
@@ -188,6 +188,8 @@
 	}
 
 	sandboxRef := b.sandboxRef
+	// Finalize immutable CRI metadata after all setters, before publication.
+	sandboxRef.criSandbox.RuntimeHandler = sandboxRef.runtimeHandler
 	b.config = nil
 	b.sandboxRef = nil
 	b.validations = 0
