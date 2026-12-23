--- cmd/aigw/run_test.go.orig
+++ cmd/aigw/run_test.go
@@ -19,9 +19,12 @@
 	"testing"
 	"time"
 
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+	"github.com/envoyproxy/gateway/cmd/envoy-gateway/root"
 	"github.com/stretchr/testify/require"
 	"github.com/tetratelabs/func-e/api"
 	gwapiv1 "sigs.k8s.io/gateway-api/apis/v1"
+	"sigs.k8s.io/yaml"
 
 	"github.com/envoyproxy/ai-gateway/internal/filterapi"
 	internaltesting "github.com/envoyproxy/ai-gateway/internal/testing"
@@ -172,6 +175,7 @@
 		stderrLogger: slog.New(slog.DiscardHandler),
 		stderr:       io.Discard,
 		tmpdir:       t.TempDir(),
+		adminAddress: "127.0.0.1",
 		adminPort:    1064,
 		extProcLauncher: func(_ context.Context, args []string, _ io.Writer) error {
 			capturedArgs = args
@@ -181,6 +185,9 @@
 	done := runCtx.mustStartExtProc(t.Context(), &filterapi.Config{Version: version.Parse()})
 	require.ErrorIs(t, <-done, mockErr)
 
+	require.Equal(t, "127.0.0.1", findFlagValue(capturedArgs, "--adminAddress"))
+	require.Equal(t, "1064", findFlagValue(capturedArgs, "--adminPort"))
+
 	cfg := requireExtProcConfigBundle(t, findFlagValue(capturedArgs, "--configBundlePath"))
 	require.Equal(t, version.Parse(), cfg.Version)
 }
@@ -393,8 +400,8 @@
 
 	for _, tt := range tests {
 		t.Run(tt.name, func(t *testing.T) {
-			ctx, cancel := context.WithCancel(t.Context())
-			defer cancel()
+			ctx, cancel := context.WithCancelCause(t.Context())
+			defer cancel(nil)
 
 			var stderr bytes.Buffer
 			handler := newRunnerErrorHandler(&stderr, cancel)
@@ -404,6 +411,8 @@
 
 			if tt.expectCancel {
 				require.Error(t, ctx.Err(), "context should be cancelled")
+				require.ErrorIs(t, root.FatalRunnerError(ctx), mockErr,
+					"the command would exit 0 after a runner failure")
 			} else {
 				require.NoError(t, ctx.Err(), "context should not be cancelled")
 			}
@@ -417,6 +426,46 @@
 	}
 }
 
+func TestCmdRun_rateLimitConfig(t *testing.T) {
+	const redis = "127.0.0.1:6379"
+
+	section, err := (&cmdRun{RateLimitTimeout: time.Second}).rateLimitConfig()
+	require.NoError(t, err)
+	require.Empty(t, section, "rate limiting is off without a Redis address")
+
+	for _, failOpen := range []bool{false, true} {
+		c := &cmdRun{
+			RateLimitRedisURL: redis,
+			RateLimitTimeout:  1500 * time.Millisecond,
+			RateLimitFailOpen: failOpen,
+		}
+		section, err = c.rateLimitConfig()
+		require.NoError(t, err)
+
+		var got struct {
+			RateLimit egv1a1.RateLimit `json:"rateLimit"`
+		}
+		require.NoError(t, yaml.UnmarshalStrict([]byte(section), &got))
+		require.Equal(t, !failOpen, got.RateLimit.FailClosed)
+		require.Equal(t, redis, *got.RateLimit.Backend.Redis.URL)
+		// The xDS runner parses the value with time.ParseDuration.
+		timeout, err := time.ParseDuration(string(*got.RateLimit.Timeout))
+		require.NoError(t, err)
+		require.Equal(t, c.RateLimitTimeout, timeout)
+	}
+}
+
+func TestCmdRun_ValidateRateLimitTimeout(t *testing.T) {
+	c := cmdRun{Path: "config.yaml", RunID: "test-run-id", dirs: newTempDirectories(t)}
+	require.NoError(t, c.Validate(), "the timeout is unused without a Redis address")
+
+	c.RateLimitRedisURL = "127.0.0.1:6379"
+	require.ErrorContains(t, c.Validate(), "rate-limit-timeout must be positive")
+
+	c.RateLimitTimeout = time.Millisecond
+	require.NoError(t, c.Validate())
+}
+
 // requireExtProcConfigBundle reads back the filter config that mustStartExtProc wrote to bundlePath.
 func requireExtProcConfigBundle(t *testing.T, bundlePath string) *filterapi.Config {
 	t.Helper()
