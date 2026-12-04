--- vendor/k8s.io/cri-streaming/pkg/streaming/remotecommand/websocket.go
+++ vendor/k8s.io/cri-streaming/pkg/streaming/remotecommand/websocket.go
@@ -48,7 +48,9 @@
 	channels[stdoutChannel] = writeChannel(opts.Stdout)
 	channels[stderrChannel] = writeChannel(opts.Stderr)
 	channels[errorChannel] = wsstream.WriteChannel
-	channels[resizeChannel] = wsstream.ReadChannel
+	// Resize events are meaningful only for TTY sessions. An unread non-TTY
+	// resize stream can otherwise block the shared WebSocket receiver.
+	channels[resizeChannel] = readChannel(opts.TTY)
 	return channels
 }
 
@@ -83,6 +85,10 @@
 		},
 		preV4Base64WebsocketProtocol: {
 			Binary:   false,
+			Channels: channels,
+		},
+		StreamProtocolV5Name: {
+			Binary:   true,
 			Channels: channels,
 		},
 		v4BinaryWebsocketProtocol: {
@@ -122,7 +128,7 @@
 	}
 
 	switch negotiatedProtocol {
-	case v4BinaryWebsocketProtocol, v4Base64WebsocketProtocol:
+	case StreamProtocolV5Name, v4BinaryWebsocketProtocol, v4Base64WebsocketProtocol:
 		ctx.writeStatus = v4WriteStatusFunc(streams[errorChannel])
 	default:
 		ctx.writeStatus = v1WriteStatusFunc(streams[errorChannel])
