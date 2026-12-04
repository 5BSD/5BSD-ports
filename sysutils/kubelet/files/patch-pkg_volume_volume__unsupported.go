--- pkg/volume/volume_unsupported.go.orig
+++ pkg/volume/volume_unsupported.go
@@ -1,4 +1,4 @@
-//go:build !linux
+//go:build !linux && !freebsd
 
 /*
 Copyright 2016 The Kubernetes Authors.
