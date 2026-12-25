--- cmd/extproc/mainlib/main.go.orig
+++ cmd/extproc/mainlib/main.go
@@ -17,6 +17,7 @@
 	"net/http"
 	"os"
 	"path"
+	"strconv"
 	"strings"
 	"time"
 
@@ -54,6 +55,7 @@
 	logLevel                               slog.Level    // log level for the external processor.
 	logFormat                              string        // log output format for the external processor, "text" or "json".
 	enableRedaction                        bool          // enable redaction of sensitive information in debug logs.
+	adminAddress                           string        // address of the admin server; empty means every address.
 	adminPort                              int           // HTTP port for the admin server (metrics and health).
 	requestHeaderAttributes                *string       // comma-separated key-value pairs for mapping HTTP request headers to otel attributes shared across metrics, spans, and access logs.
 	spanRequestHeaderAttributes            *string       // comma-separated key-value pairs for mapping HTTP request headers to otel span attributes.
@@ -135,6 +137,7 @@
 	)
 	fs.BoolVar(&flags.enableRedaction, "enableRedaction", false,
 		"Enable redaction of sensitive information in debug logs.")
+	fs.StringVar(&flags.adminAddress, "adminAddress", "", "Address the admin server listens on. Empty means every address.")
 	fs.IntVar(&flags.adminPort, "adminPort", 1064, "HTTP port for the admin server (serves /metrics and /health endpoints).")
 	fs.Func("requestHeaderAttributes",
 		"Comma-separated key-value pairs for mapping HTTP request headers to otel attributes shared across metrics, spans, and access logs. Format: x-tenant-id:tenant.id.",
@@ -271,7 +274,8 @@
 		}
 	}
 
-	adminLis, err := listen(ctx, "admin server", "tcp", fmt.Sprintf(":%d", flags.adminPort))
+	adminLis, err := listen(ctx, "admin server", "tcp",
+		adminListenAddress(flags.adminAddress, flags.adminPort))
 	if err != nil {
 		return err
 	}
@@ -501,6 +505,11 @@
 	return lis, nil
 }
 
+// adminListenAddress returns the TCP address of the admin server.
+func adminListenAddress(address string, port int) string {
+	return net.JoinHostPort(address, strconv.Itoa(port))
+}
+
 // listenAddress returns the network and address for the given address flag.
 func listenAddress(addrFlag string) (string, string) {
 	if after, ok := strings.CutPrefix(addrFlag, "unix://"); ok {
