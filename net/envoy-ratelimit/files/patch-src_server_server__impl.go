--- src/server/server_impl.go.orig
+++ src/server/server_impl.go
@@ -58,6 +58,7 @@
 	grpcAddress      string
 	grpcListenType   grpcListenType
 	debugAddress     string
+	debugEnabled     bool
 	router           *mux.Router
 	grpcServer       *grpc.Server
 	store            gostats.Store
@@ -163,31 +164,36 @@
 	return server.grpcServer
 }
 
-func (server *server) Start(ctx context.Context) {
-	go func() {
-		logger.Warnf("Listening for debug on '%s'", server.debugAddress)
-		var err error
-		server.listenerMu.Lock()
-		server.debugListener.listener, err = reuseport.Listen("tcp", server.debugAddress)
-		server.listenerMu.Unlock()
+func (server *server) startDebug() {
+	var err error
+	server.listenerMu.Lock()
+	server.debugListener.listener, err = reuseport.Listen("tcp", server.debugAddress)
+	server.listenerMu.Unlock()
 
-		if err != nil {
-			logger.Errorf("Failed to open debug HTTP listener: '%+v'", err)
-			return
-		}
-		err = http.Serve(server.debugListener.listener, server.debugListener.debugMux)
-		logger.Infof("Failed to start debug server '%+v'", err)
-	}()
+	// A debug listener that was asked for and cannot be opened is a
+	// configuration error, as it is for the other listeners.
+	if err != nil {
+		logger.Fatalf("Failed to open debug HTTP listener on '%s': %v", server.debugAddress, err)
+	}
+	logger.Warnf("Listening for debug on '%s'", server.debugAddress)
+	err = http.Serve(server.debugListener.listener, server.debugListener.debugMux)
+	logger.Infof("Failed to start debug server '%+v'", err)
+}
 
+func (server *server) Start(ctx context.Context) {
+	if server.debugEnabled {
+		go server.startDebug()
+	}
+
 	go server.startGrpc()
 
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
@@ -200,7 +206,6 @@
 }
 
 func (server *server) startGrpc() {
-	logger.Warnf("Listening for gRPC on '%s'", server.grpcAddress)
 	var lis net.Listener
 	var err error
 
@@ -216,6 +221,7 @@
 	if err != nil {
 		logger.Fatalf("Failed to listen for gRPC on '%s': %v", server.grpcAddress, err)
 	}
+	logger.Warnf("Listening for gRPC on '%s'", server.grpcAddress)
 	server.grpcServer.Serve(lis)
 }
 
@@ -282,6 +288,7 @@
 		ret.grpcListenType = tcp
 	}
 	ret.debugAddress = net.JoinHostPort(s.DebugHost, strconv.Itoa(s.DebugPort))
+	ret.debugEnabled = s.DebugEnabled
 
 	// setup config provider
 	ret.provider = getProviderImpl(s, statsManager, ret.store)
