--- pkg/common/peertracker/peertracker_test.go.orig	1979-11-30 00:00:00 UTC
+++ pkg/common/peertracker/peertracker_test.go
@@ -137,7 +137,7 @@ func TestExitDetection(t *testing.T) {
 	// We know the child has exited because we called releaseChild
 	// Call to IsAlive should now return an error
 	switch runtime.GOOS {
-	case "darwin":
+	case "darwin", "freebsd":
 		require.EqualError(t, conn.Info.Watcher.IsAlive(), "caller exit detected via kevent notification")
 		require.Len(t, test.logHook.Entries, 2)
 		firstEntry := test.logHook.Entries[0]
