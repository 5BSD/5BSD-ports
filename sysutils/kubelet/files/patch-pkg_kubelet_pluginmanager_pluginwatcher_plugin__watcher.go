--- pkg/kubelet/pluginmanager/pluginwatcher/plugin_watcher.go.orig
+++ pkg/kubelet/pluginmanager/pluginwatcher/plugin_watcher.go
@@ -70,9 +70,14 @@
 	}
 
 	go func(fsWatcher *fsnotify.Watcher) {
+		defer fsWatcher.Close()
 		for {
 			select {
-			case event := <-fsWatcher.Events:
+			case event, ok := <-fsWatcher.Events:
+				if !ok {
+					logger.Error(nil, "Plugin fsWatcher event channel closed; plugin updates will no longer be observed")
+					return
+				}
 				//TODO: Handle errors by taking corrective measures
 				if event.Has(fsnotify.Create) {
 					err := w.handleCreateEvent(ctx, event)
@@ -83,13 +88,16 @@
 					w.handleDeleteEvent(ctx, event)
 				}
 				continue
-			case err := <-fsWatcher.Errors:
+			case err, ok := <-fsWatcher.Errors:
+				if !ok {
+					logger.Error(nil, "Plugin fsWatcher error channel closed; plugin updates will no longer be observed")
+					return
+				}
 				if err != nil {
 					logger.Error(err, "FsWatcher received error")
 				}
 				continue
 			case <-stopCh:
-				w.fsWatcher.Close()
 				return
 			}
 		}
