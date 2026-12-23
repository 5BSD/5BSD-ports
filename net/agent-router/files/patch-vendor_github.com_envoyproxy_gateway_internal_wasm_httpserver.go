--- vendor/github.com/envoyproxy/gateway/internal/wasm/httpserver.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/wasm/httpserver.go
@@ -12,7 +12,9 @@
 	"encoding/base64"
 	"errors"
 	"fmt"
+	"net"
 	"net/http"
+	"strconv"
 	"strings"
 	"sync"
 	"time"
@@ -38,6 +40,9 @@
 	MaxFailedAttempts           int
 	FailedAttemptsResetInterval time.Duration
 	FailedAttemptResetDelay     time.Duration
+	// BindAddress is the address the HTTP server listens on; empty selects
+	// every address.
+	BindAddress string
 }
 
 // setDefault sets the default values for the server options if they are not set.
@@ -112,13 +117,14 @@
 }
 
 func (s *HTTPServer) Start(ctx context.Context) {
-	s.logger.Info(fmt.Sprintf("Listening on :%d", serverPort))
+	addr := net.JoinHostPort(s.BindAddress, strconv.Itoa(serverPort))
+	s.logger.Info("Listening on " + addr)
 
 	handler := http.NewServeMux()
 	handler.Handle("/", s)
 
 	s.server = &http.Server{
-		Addr:              fmt.Sprintf(":%d", serverPort),
+		Addr:              addr,
 		Handler:           handler,
 		TLSConfig:         s.TLSConfig,
 		ReadHeaderTimeout: 15 * time.Second,
