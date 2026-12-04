--- vendor/go.podman.io/image/v5/internal/pkg/platform/platform_matcher.go.orig
+++ vendor/go.podman.io/image/v5/internal/pkg/platform/platform_matcher.go
@@ -203,13 +203,23 @@
 		}
 	}
 
-	res := make([]imgspecv1.Platform, 0, len(variants))
-	for _, v := range variants {
-		res = append(res, imgspecv1.Platform{
-			OS:           wantedOS,
-			Architecture: wantedArch,
-			Variant:      v,
-		})
+	wantedOSes := []string{wantedOS}
+	// FreeBSD runtimes can run native jails and Linux ABI containers. Prefer
+	// every compatible native variant before considering Linux. An explicit
+	// OS request must never silently select a different operating system.
+	if runtime.GOOS == "freebsd" && (ctx == nil || ctx.OSChoice == "") {
+		wantedOSes = append(wantedOSes, "linux")
+	}
+
+	res := make([]imgspecv1.Platform, 0, len(variants)*len(wantedOSes))
+	for _, os := range wantedOSes {
+		for _, v := range variants {
+			res = append(res, imgspecv1.Platform{
+				OS:           os,
+				Architecture: wantedArch,
+				Variant:      v,
+			})
+		}
 	}
 	return res
 }
