--- cmd/envoy-gateway/main.go.orig
+++ cmd/envoy-gateway/main.go
@@ -6,6 +6,7 @@
 package main
 
 import (
+	"errors"
 	"fmt"
 	"os"
 
@@ -15,7 +16,11 @@
 )
 
 func main() {
-	if err := root.GetRootCommand(nil).ExecuteContext(ctrl.SetupSignalHandler()); err != nil {
+	ctx, runnerErrorHandler := root.WithFatalRunnerErrors(ctrl.SetupSignalHandler())
+	err := root.GetRootCommand(runnerErrorHandler).ExecuteContext(ctx)
+	// The server returns no error for a context that ended, so the runner
+	// error that ended it is reported here.
+	if err = errors.Join(root.FatalRunnerError(ctx), err); err != nil {
 		_, _ = fmt.Fprintln(os.Stderr, err)
 		os.Exit(1)
 	}
