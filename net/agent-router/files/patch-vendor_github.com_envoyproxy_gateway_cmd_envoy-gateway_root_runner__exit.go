--- vendor/github.com/envoyproxy/gateway/cmd/envoy-gateway/root/runner_exit.go.orig
+++ vendor/github.com/envoyproxy/gateway/cmd/envoy-gateway/root/runner_exit.go
@@ -0,0 +1,63 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package root
+
+import (
+	"context"
+	"errors"
+	"fmt"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+)
+
+// RunnerError is the error of a runner the process does not go on without.
+type RunnerError struct {
+	// Runner is the name of the runner that reported the error.
+	Runner string
+	// Err is the error the runner reported.
+	Err error
+}
+
+func (e *RunnerError) Error() string {
+	return fmt.Sprintf("%s runner: %v", e.Runner, e.Err)
+}
+
+func (e *RunnerError) Unwrap() error { return e.Err }
+
+// WithFatalRunnerErrors returns a context to run the root command with and
+// the handler to give GetRootCommand.  The first error the infrastructure
+// runner reports ends the context, so the server shuts down in order, and
+// FatalRunnerError then returns that error.
+//
+// The infrastructure runner reports an error only when a process it manages
+// on the local host (an Envoy proxy or the rate-limit service) cannot be
+// started or has exited by itself.  Nothing in the server starts such a
+// process again, so the choices are to serve without it or to end; ending
+// leaves the restart to whoever supervises the server.  The errors of the
+// other runners stay log lines: a provider error may be a configuration file
+// the operator is still editing.
+//
+// An error reported after parent is done is part of a shutdown that has
+// already begun and is not recorded.
+func WithFatalRunnerErrors(parent context.Context) (context.Context, func(runner string, err error)) {
+	ctx, cancel := context.WithCancelCause(parent)
+	return ctx, func(runner string, err error) {
+		if runner == string(egv1a1.LogComponentInfrastructureRunner) {
+			cancel(&RunnerError{Runner: runner, Err: err})
+		}
+	}
+}
+
+// FatalRunnerError returns the runner error that ended a context made by
+// WithFatalRunnerErrors, or nil when the context is not done or ended for
+// another reason.
+func FatalRunnerError(ctx context.Context) error {
+	var runnerErr *RunnerError
+	if errors.As(context.Cause(ctx), &runnerErr) {
+		return runnerErr
+	}
+	return nil
+}
