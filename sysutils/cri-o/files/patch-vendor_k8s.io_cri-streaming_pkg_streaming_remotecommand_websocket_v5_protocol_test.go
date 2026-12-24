--- /dev/null
+++ vendor/k8s.io/cri-streaming/pkg/streaming/remotecommand/websocket_v5_protocol_test.go
@@ -0,0 +1,233 @@
+package remotecommand
+
+import (
+	"context"
+	"encoding/json"
+	"errors"
+	"fmt"
+	"io"
+	"net/http"
+	"net/http/httptest"
+	"strings"
+	"testing"
+	"time"
+
+	"golang.org/x/net/websocket"
+	utilexec "k8s.io/utils/exec"
+)
+
+type fixture struct {
+	t      *testing.T
+	tty    bool
+	fail   bool
+	resize chan TerminalSize
+	input  chan string
+}
+
+func (f *fixture) run(in io.Reader, out, errout io.WriteCloser, tty bool, resize <-chan TerminalSize) error {
+	if tty != f.tty {
+		return fmt.Errorf("tty mismatch")
+	}
+	if tty {
+		select {
+		case r := <-resize:
+			f.resize <- r
+		case <-time.After(10 * time.Second):
+			return fmt.Errorf("resize timeout")
+		}
+	}
+	data, e := io.ReadAll(in)
+	if e != nil {
+		return e
+	}
+	f.input <- string(data)
+	if _, e = out.Write([]byte("stdout:" + string(data))); e != nil {
+		return e
+	}
+	if !tty {
+		if _, e = errout.Write([]byte("stderr")); e != nil {
+			return e
+		}
+	}
+	if f.fail {
+		return utilexec.CodeExitError{Err: errors.New("exit"), Code: 37}
+	}
+	return nil
+}
+func (f *fixture) ExecInContainer(_ context.Context, _, _, _ string, _ []string, in io.Reader, out, errout io.WriteCloser, tty bool, resize <-chan TerminalSize, _ time.Duration) error {
+	return f.run(in, out, errout, tty, resize)
+}
+func (f *fixture) AttachContainer(_ context.Context, _, _, _ string, in io.Reader, out, errout io.WriteCloser, tty bool, resize <-chan TerminalSize) error {
+	return f.run(in, out, errout, tty, resize)
+}
+func TestV5ExecAttachCloseAndStatus(t *testing.T) {
+	for _, kind := range []string{"exec", "attach"} {
+		for _, tty := range []bool{false, true} {
+			t.Run(fmt.Sprintf("%s_tty_%v", kind, tty), func(t *testing.T) {
+				f := &fixture{t: t, tty: tty, fail: kind == "exec", resize: make(chan TerminalSize, 1), input: make(chan string, 1)}
+				opts := &Options{Stdin: true, Stdout: true, Stderr: !tty, TTY: tty}
+				srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
+					if kind == "exec" {
+						ServeExec(w, r, f, "p", "u", "c", nil, opts, 15*time.Second, 15*time.Second, nil)
+					} else {
+						ServeAttach(w, r, f, "p", "u", "c", opts, 15*time.Second, 15*time.Second, nil)
+					}
+				}))
+				defer srv.Close()
+				cfg, e := websocket.NewConfig("ws"+strings.TrimPrefix(srv.URL, "http"), "http://localhost/")
+				if e != nil {
+					t.Fatal(e)
+				}
+				cfg.Protocol = []string{"v5.channel.k8s.io"}
+				ws, e := websocket.DialConfig(cfg)
+				if e != nil {
+					t.Fatal(e)
+				}
+				defer ws.Close()
+				_ = ws.SetDeadline(time.Now().Add(15 * time.Second))
+				if ws.Config().Protocol[0] != "v5.channel.k8s.io" {
+					t.Fatalf("negotiated %v", ws.Config().Protocol)
+				}
+				if tty {
+					if e = websocket.Message.Send(ws, append([]byte{4}, []byte(`{"Width":80,"Height":24}`)...)); e != nil {
+						t.Fatal(e)
+					}
+				}
+				if e = websocket.Message.Send(ws, append([]byte{0}, []byte("payload")...)); e != nil {
+					t.Fatal(e)
+				}
+				if e = websocket.Message.Send(ws, []byte{255, 0}); e != nil {
+					t.Fatal(e)
+				}
+				var stdout, stderr, status string
+				for status == "" {
+					var frame []byte
+					if e = websocket.Message.Receive(ws, &frame); e != nil {
+						t.Fatalf("receive %v stdout=%q", e, stdout)
+					}
+					if len(frame) == 0 {
+						continue
+					}
+					switch frame[0] {
+					case 1:
+						stdout += string(frame[1:])
+					case 2:
+						stderr += string(frame[1:])
+					case 3:
+						status += string(frame[1:])
+					}
+				}
+				if stdout != "stdout:payload" {
+					t.Fatalf("stdout %q", stdout)
+				}
+				if !tty && stderr != "stderr" {
+					t.Fatalf("stderr %q", stderr)
+				}
+				var parsed streamStatus
+				if e = json.Unmarshal([]byte(status), &parsed); e != nil {
+					t.Fatalf("malformed status %q: %v", status, e)
+				}
+				if kind == "exec" && (parsed.Status != statusFailure || parsed.Reason != NonZeroExitCodeReason || parsed.Details == nil || len(parsed.Details.Causes) != 1 || parsed.Details.Causes[0].Type != ExitCodeCauseType || parsed.Details.Causes[0].Message != "37") {
+					t.Fatalf("status %+v", parsed)
+				}
+				if kind == "attach" && parsed.Status != statusSuccess {
+					t.Fatalf("status %+v", parsed)
+				}
+
+				select {
+				case input := <-f.input:
+					if input != "payload" {
+						t.Fatal(input)
+					}
+				default:
+					t.Fatal("stdin close did not reach handler")
+				}
+				if tty {
+					select {
+					case size := <-f.resize:
+						if size.Width != 80 || size.Height != 24 {
+							t.Fatal(size)
+						}
+					default:
+						t.Fatal("missing resize")
+					}
+				}
+			})
+		}
+	}
+}
+
+func TestLegacyV4StatusRemainsJSON(t *testing.T) {
+	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
+		ctx, ok := createWebSocketStreams(r, w, &Options{Stdout: true}, 15*time.Second)
+		if !ok {
+			return
+		}
+		defer ctx.conn.Close()
+		_ = ctx.writeStatus(&streamStatusError{ErrStatus: streamStatus{Status: statusFailure, Reason: NonZeroExitCodeReason}})
+	}))
+	defer srv.Close()
+	cfg, err := websocket.NewConfig("ws"+strings.TrimPrefix(srv.URL, "http"), "http://localhost/")
+	if err != nil {
+		t.Fatal(err)
+	}
+	cfg.Protocol = []string{"v4.channel.k8s.io"}
+	ws, err := websocket.DialConfig(cfg)
+	if err != nil {
+		t.Fatal(err)
+	}
+	defer ws.Close()
+	_ = ws.SetDeadline(time.Now().Add(15 * time.Second))
+	if ws.Config().Protocol[0] != "v4.channel.k8s.io" {
+		t.Fatal(ws.Config().Protocol)
+	}
+	for {
+		var frame []byte
+		if err = websocket.Message.Receive(ws, &frame); err != nil {
+			t.Fatal(err)
+		}
+		if len(frame) > 1 && frame[0] == 3 {
+			if !strings.Contains(string(frame[1:]), `"reason":"NonZeroExitCode"`) {
+				t.Fatalf("bad v4 status: %s", frame[1:])
+			}
+			break
+		}
+	}
+}
+
+func TestV5MalformedCloseStopsConnection(t *testing.T) {
+	for _, frame := range [][]byte{{255}, {255, 0, 1}, {255, 99}} {
+		t.Run(fmt.Sprintf("%v", frame), func(t *testing.T) {
+			done := make(chan struct{}, 1)
+			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
+				ctx, ok := createWebSocketStreams(r, w, &Options{Stdin: true, Stdout: true}, 15*time.Second)
+				if !ok {
+					return
+				}
+				defer ctx.conn.Close()
+				_, _ = io.Copy(io.Discard, ctx.stdinStream)
+				done <- struct{}{}
+			}))
+			defer srv.Close()
+			cfg, err := websocket.NewConfig("ws"+strings.TrimPrefix(srv.URL, "http"), "http://localhost/")
+			if err != nil {
+				t.Fatal(err)
+			}
+			cfg.Protocol = []string{"v5.channel.k8s.io"}
+			ws, err := websocket.DialConfig(cfg)
+			if err != nil {
+				t.Fatal(err)
+			}
+			defer ws.Close()
+			_ = ws.SetDeadline(time.Now().Add(15 * time.Second))
+			if err = websocket.Message.Send(ws, frame); err != nil {
+				t.Fatal(err)
+			}
+			select {
+			case <-done:
+			case <-time.After(15 * time.Second):
+				t.Fatal("malformed close did not close input")
+			}
+		})
+	}
+}
