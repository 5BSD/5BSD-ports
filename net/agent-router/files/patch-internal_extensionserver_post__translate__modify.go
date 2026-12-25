--- internal/extensionserver/post_translate_modify.go.orig
+++ internal/extensionserver/post_translate_modify.go
@@ -209,6 +209,12 @@
 			},
 		})
 		s.log.Info("Added extproc-uds cluster to the list of clusters")
+	}
+
+	// Restrict the aigw run Gateway listeners to the local machine. Done before the MCP backend
+	// listener is added; that one is internal and already bound to loopback.
+	if err = s.hardenStandaloneListeners(req.Listeners); err != nil {
+		return nil, fmt.Errorf("failed to restrict the stand-alone listeners: %w", err)
 	}
 
 	// Generate the resources needed to support MCP Gateway functionality.
