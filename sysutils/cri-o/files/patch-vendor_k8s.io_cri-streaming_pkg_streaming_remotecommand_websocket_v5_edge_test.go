--- /dev/null
+++ vendor/k8s.io/cri-streaming/pkg/streaming/remotecommand/websocket_v5_edge_test.go
@@ -0,0 +1,250 @@
+package remotecommand
+
+import (
+	"bytes"
+	"encoding/json"
+	"fmt"
+	"golang.org/x/net/websocket"
+	"io"
+	"net/http"
+	"net/http/httptest"
+	"strings"
+	"testing"
+	"time"
+)
+
+const edgeTimeout = 15 * time.Second
+
+func dialEdge(t *testing.T, url string, protocols ...string) (*websocket.Conn, error) {
+	t.Helper()
+	c, e := websocket.NewConfig("ws"+strings.TrimPrefix(url, "http"), "http://localhost/")
+	if e != nil {
+		t.Fatal(e)
+	}
+	c.Protocol = protocols
+	ws, e := websocket.DialConfig(c)
+	if e == nil {
+		_ = ws.SetDeadline(time.Now().Add(edgeTimeout))
+	}
+	return ws, e
+}
+func receiveStatus(t *testing.T, ws *websocket.Conn) (string, streamStatus) {
+	t.Helper()
+	var output bytes.Buffer
+	for {
+		var frame []byte
+		if e := websocket.Message.Receive(ws, &frame); e != nil {
+			t.Fatalf("receive: %v", e)
+		}
+		if len(frame) == 0 {
+			continue
+		}
+		switch frame[0] {
+		case 1:
+			output.Write(frame[1:])
+		case 3:
+			if len(frame) == 1 {
+				continue
+			}
+			var s streamStatus
+			if e := json.Unmarshal(frame[1:], &s); e != nil {
+				t.Fatalf("status JSON: %v", e)
+			}
+			return output.String(), s
+		}
+	}
+}
+func TestV5ProtocolPreferenceAndFallback(t *testing.T) {
+	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
+		ctx, ok := createWebSocketStreams(r, w, &Options{Stdout: true}, edgeTimeout)
+		if !ok {
+			return
+		}
+		defer ctx.conn.Close()
+		_ = ctx.writeStatus(&streamStatusError{ErrStatus: streamStatus{Status: statusSuccess}})
+	}))
+	defer srv.Close()
+	for _, tc := range []struct {
+		name  string
+		offer []string
+		want  string
+		fail  bool
+	}{
+		{"v5 preferred", []string{"v5.channel.k8s.io", "v4.channel.k8s.io"}, "v5.channel.k8s.io", false},
+		{"v4 preferred", []string{"v4.channel.k8s.io", "v5.channel.k8s.io"}, "v4.channel.k8s.io", false},
+		{"unknown falls back", []string{"v99.channel.k8s.io", "v4.channel.k8s.io"}, "v4.channel.k8s.io", false},
+		{"unknown only", []string{"v99.channel.k8s.io"}, "", true},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			ws, err := dialEdge(t, srv.URL, tc.offer...)
+			if tc.fail {
+				if err == nil {
+					ws.Close()
+					t.Fatal("unsupported protocol accepted")
+				}
+				return
+			}
+			if err != nil {
+				t.Fatal(err)
+			}
+			defer ws.Close()
+			if got := ws.Config().Protocol; len(got) != 1 || got[0] != tc.want {
+				t.Fatalf("negotiated %v", got)
+			}
+			_, s := receiveStatus(t, ws)
+			if s.Status != statusSuccess {
+				t.Fatal(s)
+			}
+		})
+	}
+}
+func TestV5EmptyStdinAndDisabledStdin(t *testing.T) {
+	for _, enabled := range []bool{true, false} {
+		t.Run(fmt.Sprintf("enabled_%v", enabled), func(t *testing.T) {
+			done := make(chan string, 1)
+			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
+				ctx, ok := createWebSocketStreams(r, w, &Options{Stdin: enabled, Stdout: true}, edgeTimeout)
+				if !ok {
+					return
+				}
+				defer ctx.conn.Close()
+				if enabled {
+					b, e := io.ReadAll(ctx.stdinStream)
+					if e != nil {
+						done <- "read-error"
+						return
+					}
+					done <- string(b)
+				} else {
+					done <- "disabled"
+				}
+				_ = ctx.writeStatus(&streamStatusError{ErrStatus: streamStatus{Status: statusSuccess}})
+			}))
+			defer srv.Close()
+			ws, e := dialEdge(t, srv.URL, "v5.channel.k8s.io")
+			if e != nil {
+				t.Fatal(e)
+			}
+			defer ws.Close()
+			if enabled {
+				if e = websocket.Message.Send(ws, []byte{255, 0}); e != nil {
+					t.Fatal(e)
+				}
+			}
+			_, s := receiveStatus(t, ws)
+			if s.Status != statusSuccess {
+				t.Fatal(s)
+			}
+			got := <-done
+			if enabled && got != "" || !enabled && got != "disabled" {
+				t.Fatal(got)
+			}
+		})
+	}
+}
+func TestV5LargeChunkedOutputAndCloseIsolation(t *testing.T) {
+	payload := bytes.Repeat([]byte("frame-data-"), 16384)
+	done := make(chan string, 1)
+	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
+		ctx, ok := createWebSocketStreams(r, w, &Options{Stdin: true, Stdout: true}, edgeTimeout)
+		if !ok {
+			return
+		}
+		defer ctx.conn.Close()
+		b, e := io.ReadAll(ctx.stdinStream)
+		if e != nil {
+			done <- e.Error()
+			return
+		}
+		done <- string(b)
+		for off := 0; off < len(payload); off += 1024 {
+			end := off + 1024
+			if end > len(payload) {
+				end = len(payload)
+			}
+			if _, e = ctx.stdoutStream.Write(payload[off:end]); e != nil {
+				return
+			}
+		}
+		_ = ctx.writeStatus(&streamStatusError{ErrStatus: streamStatus{Status: statusSuccess}})
+	}))
+	defer srv.Close()
+	ws, e := dialEdge(t, srv.URL, "v5.channel.k8s.io")
+	if e != nil {
+		t.Fatal(e)
+	}
+	defer ws.Close()
+	for _, p := range [][]byte{{0, 'a'}, {0, 'b'}, {255, 0}, {255, 0}} {
+		if e = websocket.Message.Send(ws, p); e != nil {
+			t.Fatal(e)
+		}
+	}
+	out, s := receiveStatus(t, ws)
+	if !bytes.Equal([]byte(out), payload) || s.Status != statusSuccess {
+		t.Fatalf("payload size=%d status=%+v", len(out), s)
+	}
+	if got := <-done; got != "ab" {
+		t.Fatalf("input %q", got)
+	}
+}
+func TestV5ClientDisconnectClosesInput(t *testing.T) {
+	done := make(chan struct{}, 1)
+	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
+		ctx, ok := createWebSocketStreams(r, w, &Options{Stdin: true, Stdout: true}, edgeTimeout)
+		if !ok {
+			return
+		}
+		defer ctx.conn.Close()
+		_, _ = io.Copy(io.Discard, ctx.stdinStream)
+		done <- struct{}{}
+	}))
+	defer srv.Close()
+	ws, e := dialEdge(t, srv.URL, "v5.channel.k8s.io")
+	if e != nil {
+		t.Fatal(e)
+	}
+	if e = ws.Close(); e != nil {
+		t.Fatal(e)
+	}
+	select {
+	case <-done:
+	case <-time.After(edgeTimeout):
+		t.Fatal("disconnect did not unblock stdin")
+	}
+}
+
+func TestV5OtherChannelCloseKeepsStdinOpen(t *testing.T) {
+	done := make(chan string, 1)
+	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
+		ctx, ok := createWebSocketStreams(r, w, &Options{Stdin: true, Stdout: true, TTY: true}, edgeTimeout)
+		if !ok {
+			return
+		}
+		defer ctx.conn.Close()
+		b, e := io.ReadAll(ctx.stdinStream)
+		if e != nil {
+			done <- e.Error()
+			return
+		}
+		done <- string(b)
+		_ = ctx.writeStatus(&streamStatusError{ErrStatus: streamStatus{Status: statusSuccess}})
+	}))
+	defer srv.Close()
+	ws, e := dialEdge(t, srv.URL, "v5.channel.k8s.io")
+	if e != nil {
+		t.Fatal(e)
+	}
+	defer ws.Close()
+	for _, frame := range [][]byte{{255, 4}, {0, 'x'}, {255, 0}} {
+		if e = websocket.Message.Send(ws, frame); e != nil {
+			t.Fatal(e)
+		}
+	}
+	_, status := receiveStatus(t, ws)
+	if status.Status != statusSuccess {
+		t.Fatal(status)
+	}
+	if s := <-done; s != "x" {
+		t.Fatal(s)
+	}
+}
