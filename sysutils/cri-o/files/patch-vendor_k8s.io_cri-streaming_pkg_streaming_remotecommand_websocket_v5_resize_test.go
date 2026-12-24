--- /dev/null
+++ vendor/k8s.io/cri-streaming/pkg/streaming/remotecommand/websocket_v5_resize_test.go
@@ -0,0 +1,73 @@
+package remotecommand
+
+import (
+	"context"
+	"golang.org/x/net/websocket"
+	"io"
+	"net/http"
+	"net/http/httptest"
+	"testing"
+	"time"
+)
+
+func TestNonTTYResizeIgnoredAndInputProgresses(t *testing.T) {
+	for _, protocol := range []string{"v4.channel.k8s.io", "v5.channel.k8s.io"} {
+		t.Run(protocol, func(t *testing.T) {
+			ready := make(chan struct{})
+			arrived := make(chan error, 1)
+			finish := make(chan struct{})
+			serverDone := make(chan struct{})
+			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
+				defer close(serverDone)
+				reqctx, cancel := context.WithCancel(r.Context())
+				defer cancel()
+				ctx, ok := createStreams(r.WithContext(reqctx), w, &Options{Stdin: true, Stdout: true, TTY: false}, nil, 15*time.Second, 15*time.Second)
+				if !ok {
+					return
+				}
+				defer ctx.conn.Close()
+				go func() {
+					b := make([]byte, 1)
+					_, e := io.ReadFull(ctx.stdinStream, b)
+					if e == nil && b[0] != 'x' {
+						e = io.ErrUnexpectedEOF
+					}
+					arrived <- e
+				}()
+				close(ready)
+				<-finish
+				cancel()
+				_ = ctx.conn.Close()
+			}))
+			defer srv.Close()
+			ws, e := dialEdge(t, srv.URL, protocol)
+			if e != nil {
+				t.Fatal(e)
+			}
+			defer ws.Close()
+			<-ready
+			for _, frame := range [][]byte{append([]byte{4}, []byte("{\"Width\":80,\"Height\":24}\n")...), append([]byte{4}, []byte("{\"Width\":81,\"Height\":25}\n")...), {0, 'x'}} {
+				if e = websocket.Message.Send(ws, frame); e != nil {
+					close(finish)
+					t.Fatal(e)
+				}
+			}
+			select {
+			case e := <-arrived:
+				if e != nil {
+					close(finish)
+					t.Fatal(e)
+				}
+			case <-time.After(15 * time.Second):
+				close(finish)
+				t.Fatal("non-TTY resize blocked stdin")
+			}
+			close(finish)
+			select {
+			case <-serverDone:
+			case <-time.After(15 * time.Second):
+				t.Fatal("server cleanup failed")
+			}
+		})
+	}
+}
