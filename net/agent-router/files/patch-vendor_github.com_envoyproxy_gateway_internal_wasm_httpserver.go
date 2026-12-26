--- vendor/github.com/envoyproxy/gateway/internal/wasm/httpserver.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/wasm/httpserver.go
@@ -35,14 +35,22 @@
 	// Salt is used as a hash salt to generate an unguessable path for the Wasm module.
 	Salt []byte
 	// TLSConfig is the TLS configuration for the HTTP server.
-	TLSConfig                   *tls.Config
+	TLSConfig *tls.Config
+	// ListenAddr is the address the HTTP server listens on. Defaults to ":18002".
+	ListenAddr                  string
 	MaxFailedAttempts           int
 	FailedAttemptsResetInterval time.Duration
 	FailedAttemptResetDelay     time.Duration
 }
+
+// LoopbackListenAddr serves only clients on the same host.
+var LoopbackListenAddr = fmt.Sprintf("127.0.0.1:%d", serverPort)
 
 // setDefault sets the default values for the server options if they are not set.
 func (o *ServerOptions) setDefault() {
+	if o.ListenAddr == "" {
+		o.ListenAddr = fmt.Sprintf(":%d", serverPort)
+	}
 	if o.MaxFailedAttempts == 0 {
 		o.MaxFailedAttempts = defaultMaxFailedAttempts
 	}
@@ -118,13 +126,13 @@
 }
 
 func (s *HTTPServer) Start(ctx context.Context) {
-	s.logger.Info(fmt.Sprintf("Listening on :%d", serverPort))
+	s.logger.Info(fmt.Sprintf("Listening on %s", s.ListenAddr))
 
 	handler := http.NewServeMux()
 	handler.Handle("/", s)
 
 	s.server = &http.Server{
-		Addr:              fmt.Sprintf(":%d", serverPort),
+		Addr:              s.ListenAddr,
 		Handler:           handler,
 		TLSConfig:         s.TLSConfig,
 		ReadHeaderTimeout: 15 * time.Second,
