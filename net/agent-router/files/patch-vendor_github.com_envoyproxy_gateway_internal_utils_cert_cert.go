--- vendor/github.com/envoyproxy/gateway/internal/utils/cert/cert.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/utils/cert/cert.go
@@ -27,6 +27,9 @@
 		// * https://apple.stackexchange.com/questions/226375/where-are-the-root-cas-stored-on-os-x
 		// * https://superuser.com/questions/992167/where-are-digital-certificates-physically-stored-on-a-mac-os-x-machine
 		return "/opt/homebrew/etc/ca-certificates/cert.pem"
+	case "freebsd":
+		// The bundle certctl(8) maintains in the base system.
+		return "/etc/ssl/cert.pem"
 	default:
 		return CanonicalCertPath
 	}
