--- test/server/server_impl_test.go.orig	1979-11-30 00:00:00 UTC
+++ test/server/server_impl_test.go
@@ -4,14 +4,17 @@ import (
 	"context"
 	"fmt"
 	"io"
+	"net"
 	"net/http"
 	"net/http/httptest"
 	"os"
 	"os/signal"
 	"path/filepath"
+	"strconv"
 	"strings"
 	"syscall"
 	"testing"
+	"time"
 
 	gostats "github.com/lyft/gostats"
 	"github.com/stretchr/testify/mock"
@@ -54,6 +57,70 @@ func TestMemcacheServerStartsHealthy(t *testing.T) {
 	assert.Equal(t, http.StatusOK, recorder.Code)
 }
 
+// freePort returns a port of 127.0.0.1 that nothing listens on.
+func freePort(t *testing.T) int {
+	t.Helper()
+	listener, err := net.Listen("tcp", "127.0.0.1:0")
+	if err != nil {
+		t.Fatal(err)
+	}
+	defer listener.Close()
+	return listener.Addr().(*net.TCPAddr).Port
+}
+
+func TestDebugEnabled(t *testing.T) {
+	for _, enabled := range []bool{true, false} {
+		t.Run(strconv.FormatBool(enabled), func(t *testing.T) {
+			runtimeRoot := t.TempDir()
+			if err := os.Mkdir(filepath.Join(runtimeRoot, "config"), 0o755); err != nil {
+				t.Fatal(err)
+			}
+
+			s := settings.NewSettings()
+			s.BackendType = "memcache"
+			s.RuntimePath = runtimeRoot
+			s.RuntimeSubdirectory = ""
+			s.RuntimeAppDirectory = "config"
+			s.RuntimeWatchRoot = false
+			s.Host, s.Port = "127.0.0.1", freePort(t)
+			s.GrpcHost, s.GrpcPort = "127.0.0.1", freePort(t)
+			s.DebugHost, s.DebugPort = "127.0.0.1", freePort(t)
+			s.DebugEnabled = enabled
+
+			store := gostats.NewStore(gostats.NewNullSink(), false)
+			srv := server.NewServer(s, "ratelimit", stats.NewStatManager(store, s), nil)
+
+			ctx, cancel := context.WithCancel(context.Background())
+			stopped := make(chan struct{})
+			go func() {
+				defer close(stopped)
+				srv.Start(ctx)
+			}()
+			defer func() {
+				cancel()
+				<-stopped
+			}()
+
+			answers := func(port int) func() bool {
+				return func() bool {
+					conn, err := net.Dial("tcp", net.JoinHostPort("127.0.0.1", strconv.Itoa(port)))
+					if err != nil {
+						return false
+					}
+					conn.Close()
+					return true
+				}
+			}
+			assert.Eventually(t, answers(s.Port), 10*time.Second, 10*time.Millisecond)
+			if enabled {
+				assert.Eventually(t, answers(s.DebugPort), 10*time.Second, 10*time.Millisecond)
+			} else {
+				assert.Never(t, answers(s.DebugPort), time.Second, 50*time.Millisecond)
+			}
+		})
+	}
+}
+
 func assertHttpResponse(t *testing.T,
 	handler http.HandlerFunc,
 	requestBody string,
