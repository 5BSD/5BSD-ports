Two separate changes in one file:
1. DEBUG_ENABLED = false leaves the debug listener closed (the hunks that name
   debugEnabled, with the patches to settings.go, README.md and the tests).
2. "Listening for ..." is logged once the socket is bound, not before (the hunks
   that move a logger.Warnf).

--- src/server/server_impl.go.orig	1979-11-30 00:00:00 UTC
+++ src/server/server_impl.go
@@ -58,6 +58,7 @@ type server struct {
 	grpcAddress      string
 	grpcListenType   grpcListenType
 	debugAddress     string
+	debugEnabled     bool
 	router           *mux.Router
 	grpcServer       *grpc.Server
 	store            gostats.Store
@@ -165,7 +166,9 @@ func (server *server) GrpcServer() *grpc.Server {
 
 func (server *server) Start(ctx context.Context) {
 	go func() {
-		logger.Warnf("Listening for debug on '%s'", server.debugAddress)
+		if !server.debugEnabled {
+			return
+		}
 		var err error
 		server.listenerMu.Lock()
 		server.debugListener.listener, err = reuseport.Listen("tcp", server.debugAddress)
@@ -175,6 +178,7 @@ func (server *server) Start(ctx context.Context) {
 			logger.Errorf("Failed to open debug HTTP listener: '%+v'", err)
 			return
 		}
+		logger.Warnf("Listening for debug on '%s'", server.debugAddress)
 		err = http.Serve(server.debugListener.listener, server.debugListener.debugMux)
 		logger.Infof("Failed to start debug server '%+v'", err)
 	}()
@@ -183,11 +187,11 @@ func (server *server) Start(ctx context.Context) {
 
 	server.handleGracefulShutdown(ctx)
 
-	logger.Warnf("Listening for HTTP on '%s'", server.httpAddress)
 	list, err := reuseport.Listen("tcp", server.httpAddress)
 	if err != nil {
 		logger.Fatalf("Failed to open HTTP listener: '%+v'", err)
 	}
+	logger.Warnf("Listening for HTTP on '%s'", server.httpAddress)
 	srv := &http.Server{Handler: server.router}
 	server.listenerMu.Lock()
 	server.httpServer = srv
@@ -200,7 +204,6 @@ func (server *server) Start(ctx context.Context) {
 }
 
 func (server *server) startGrpc() {
-	logger.Warnf("Listening for gRPC on '%s'", server.grpcAddress)
 	var lis net.Listener
 	var err error
 
@@ -216,6 +219,7 @@ func (server *server) startGrpc() {
 	if err != nil {
 		logger.Fatalf("Failed to listen for gRPC on '%s': %v", server.grpcAddress, err)
 	}
+	logger.Warnf("Listening for gRPC on '%s'", server.grpcAddress)
 	server.grpcServer.Serve(lis)
 }
 
@@ -282,6 +286,7 @@ func newServer(s settings.Settings, name string, statsManager stats.Manager, loc
 		ret.grpcListenType = tcp
 	}
 	ret.debugAddress = net.JoinHostPort(s.DebugHost, strconv.Itoa(s.DebugPort))
+	ret.debugEnabled = s.DebugEnabled
 
 	// setup config provider
 	ret.provider = getProviderImpl(s, statsManager, ret.store)
