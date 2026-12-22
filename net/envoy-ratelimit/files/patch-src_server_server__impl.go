--- src/server/server_impl.go.orig
+++ src/server/server_impl.go
@@ -200,7 +200,6 @@
 }
 
 func (server *server) startGrpc() {
-	logger.Warnf("Listening for gRPC on '%s'", server.grpcAddress)
 	var lis net.Listener
 	var err error
 
@@ -216,6 +215,7 @@
 	if err != nil {
 		logger.Fatalf("Failed to listen for gRPC on '%s': %v", server.grpcAddress, err)
 	}
+	logger.Warnf("Listening for gRPC on '%s'", server.grpcAddress)
 	server.grpcServer.Serve(lis)
 }
 
