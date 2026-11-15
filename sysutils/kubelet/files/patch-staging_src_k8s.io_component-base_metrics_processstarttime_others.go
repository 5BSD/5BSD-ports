--- staging/src/k8s.io/component-base/metrics/processstarttime_others.go.orig
+++ staging/src/k8s.io/component-base/metrics/processstarttime_others.go
@@ -1,4 +1,4 @@
-//go:build !windows
+//go:build !windows && !freebsd
 
 /*
 Copyright 2019 The Kubernetes Authors.
