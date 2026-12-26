--- cmd/aigw/run_test.go.orig
+++ cmd/aigw/run_test.go
@@ -14,14 +14,19 @@
 	"log/slog"
 	"os"
 	"path/filepath"
+	"regexp"
 	"runtime"
 	"strings"
+	"sync"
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
@@ -172,6 +177,7 @@
 		stderrLogger: slog.New(slog.DiscardHandler),
 		stderr:       io.Discard,
 		tmpdir:       t.TempDir(),
+		adminAddress: "127.0.0.1",
 		adminPort:    1064,
 		extProcLauncher: func(_ context.Context, args []string, _ io.Writer) error {
 			capturedArgs = args
@@ -181,6 +187,9 @@
 	done := runCtx.mustStartExtProc(t.Context(), &filterapi.Config{Version: version.Parse()})
 	require.ErrorIs(t, <-done, mockErr)
 
+	require.Equal(t, "127.0.0.1", findFlagValue(capturedArgs, "--adminAddress"))
+	require.Equal(t, "1064", findFlagValue(capturedArgs, "--adminPort"))
+
 	cfg := requireExtProcConfigBundle(t, findFlagValue(capturedArgs, "--configBundlePath"))
 	require.Equal(t, version.Parse(), cfg.Version)
 }
@@ -339,7 +348,7 @@
 			listenerPort := 1975
 
 			dirs := newTempDirectories(t)
-			middleware := newEnvoyRunMiddleware(dirs, "test-run", start, listenerPort, &stdout, &stderr)
+			middleware := newEnvoyRunMiddleware(dirs, "test-run", start, "localhost", listenerPort, &stdout, &stderr)
 			require.NotNil(t, middleware)
 
 			err := middleware(func(ctx context.Context, args []string, options ...api.RunOption) error {
@@ -393,8 +402,8 @@
 
 	for _, tt := range tests {
 		t.Run(tt.name, func(t *testing.T) {
-			ctx, cancel := context.WithCancel(t.Context())
-			defer cancel()
+			ctx, cancel := context.WithCancelCause(t.Context())
+			defer cancel(nil)
 
 			var stderr bytes.Buffer
 			handler := newRunnerErrorHandler(&stderr, cancel)
@@ -404,6 +413,8 @@
 
 			if tt.expectCancel {
 				require.Error(t, ctx.Err(), "context should be cancelled")
+				require.ErrorIs(t, root.FatalRunnerError(ctx), mockErr,
+					"the command would exit 0 after a runner failure")
 			} else {
 				require.NoError(t, ctx.Err(), "context should not be cancelled")
 			}
@@ -414,9 +425,72 @@
 				require.Empty(t, stderr.String())
 			}
 		})
+	}
+}
+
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
+		require.Equal(t, gwapiv1.Duration("1s500ms"), *got.RateLimit.Timeout)
+		timeout, err := time.ParseDuration(string(*got.RateLimit.Timeout))
+		require.NoError(t, err)
+		require.Equal(t, c.RateLimitTimeout, timeout)
 	}
 }
 
+func TestCmdRun_ValidateRateLimitTimeout(t *testing.T) {
+	c := cmdRun{Path: "config.yaml", RunID: "test-run-id", dirs: newTempDirectories(t)}
+	require.NoError(t, c.Validate(), "the timeout is unused without a Redis address")
+
+	c.RateLimitRedisURL = "127.0.0.1:6379"
+	for _, timeout := range []time.Duration{0, -time.Second, time.Microsecond, 1500 * time.Microsecond, 100000 * time.Second} {
+		c.RateLimitTimeout = timeout
+		require.ErrorContains(t, c.Validate(), "rate-limit-timeout must be", timeout)
+	}
+	for _, timeout := range []time.Duration{time.Millisecond, 1500 * time.Millisecond, maxGatewayDuration} {
+		c.RateLimitTimeout = timeout
+		require.NoError(t, c.Validate())
+	}
+}
+
+func Test_gatewayDuration(t *testing.T) {
+	// The pattern of the Gateway API's Duration type.
+	pattern := regexp.MustCompile(`^([0-9]{1,5}(h|m|s|ms)){1,4}$`)
+	for duration, expected := range map[time.Duration]gwapiv1.Duration{
+		time.Millisecond:        "1ms",
+		time.Second:             "1s",
+		1500 * time.Millisecond: "1s500ms",
+		90 * time.Minute:        "5400s",
+		maxGatewayDuration:      "99999s",
+	} {
+		got := gatewayDuration(duration)
+		require.Equal(t, expected, got)
+		require.Regexp(t, pattern, string(got))
+		parsed, err := time.ParseDuration(string(got))
+		require.NoError(t, err)
+		require.Equal(t, duration, parsed)
+	}
+}
+
 // requireExtProcConfigBundle reads back the filter config that mustStartExtProc wrote to bundlePath.
 func requireExtProcConfigBundle(t *testing.T, bundlePath string) *filterapi.Config {
 	t.Helper()
@@ -478,6 +552,30 @@
 		require.Equal(t, &filterapi.FileIDEncryption{Seed: "file-seed", Iterations: 5678}, cfg.FileIDEncryption)
 		require.Equal(t, &filterapi.MCPSessionEncryption{Seed: "mcp-seed", Iterations: 1234}, cfg.MCPConfig.SessionEncryption)
 	})
+	t.Run("fallback file id seed", func(t *testing.T) {
+		t.Setenv(fileIDEncryptionSeedEnvVar, "")
+		seedCtx := &runCmdContext{fileIDEncryptionIterations: 5678, fileIDEncryptionSeed: "saved-seed"}
+		cfg := &filterapi.Config{}
+		seedCtx.setEncryptionSeeds(cfg)
+		require.Equal(t, &filterapi.FileIDEncryption{Seed: "saved-seed", Iterations: 5678}, cfg.FileIDEncryption)
+
+		// The environment takes precedence.
+		t.Setenv(fileIDEncryptionSeedEnvVar, "env-seed")
+		seedCtx.setEncryptionSeeds(cfg)
+		require.Equal(t, "env-seed", cfg.FileIDEncryption.Seed)
+	})
+	t.Run("fallback MCP session seed", func(t *testing.T) {
+		t.Setenv(mcpSessionEncryptionSeedEnvVar, "")
+		seedCtx := &runCmdContext{mcpSessionEncryptionIterations: 1234, mcpSessionEncryptionSeed: "saved-mcp-seed"}
+		cfg := &filterapi.Config{MCPConfig: &filterapi.MCPConfig{}}
+		seedCtx.setEncryptionSeeds(cfg)
+		require.Equal(t, &filterapi.MCPSessionEncryption{Seed: "saved-mcp-seed", Iterations: 1234}, cfg.MCPConfig.SessionEncryption)
+
+		// The environment takes precedence.
+		t.Setenv(mcpSessionEncryptionSeedEnvVar, "env-mcp-seed")
+		seedCtx.setEncryptionSeeds(cfg)
+		require.Equal(t, "env-mcp-seed", cfg.MCPConfig.SessionEncryption.Seed)
+	})
 	t.Run("no MCP config", func(t *testing.T) {
 		t.Setenv(mcpSessionEncryptionSeedEnvVar, "mcp-seed")
 		cfg := &filterapi.Config{}
@@ -503,4 +601,134 @@
 	require.NotContains(t, strings.Join(capturedArgs, " "), "file-seed")
 	cfg := requireExtProcConfigBundle(t, findFlagValue(capturedArgs, "--configBundlePath"))
 	require.Equal(t, "file-seed", cfg.FileIDEncryption.Seed)
+}
+
+func TestListenerHost(t *testing.T) {
+	for address, expected := range map[string]string{
+		"127.0.0.1":   "localhost",
+		"::1":         "localhost",
+		"0.0.0.0":     "localhost",
+		"::":          "localhost",
+		"192.168.1.5": "192.168.1.5",
+		"fd00::1":     "fd00::1",
+	} {
+		require.Equal(t, expected, listenerHost(address), address)
+	}
+}
+
+func Test_mcpSessionSeedForRun(t *testing.T) {
+	t.Run("generated and saved when missing, then reused", func(t *testing.T) {
+		seedPath := filepath.Join(t.TempDir(), "aigw", mcpSessionEncryptionSeedFile)
+		var stderr bytes.Buffer
+		seed := mcpSessionSeedForRun(seedPath, &stderr)
+		require.NotEmpty(t, seed)
+		require.NotEqual(t, "default-insecure-seed", seed)
+		require.Empty(t, stderr.String())
+		raw, err := os.ReadFile(seedPath)
+		require.NoError(t, err)
+		require.Equal(t, seed, strings.TrimSpace(string(raw)))
+		info, err := os.Stat(seedPath)
+		require.NoError(t, err)
+		require.Equal(t, os.FileMode(0o600), info.Mode().Perm())
+
+		require.Equal(t, seed, mcpSessionSeedForRun(seedPath, &stderr), "later runs reuse the saved seed")
+		require.Empty(t, stderr.String())
+	})
+
+	t.Run("unwritable location still returns a random seed", func(t *testing.T) {
+		// The parent of the seed path is a regular file, so neither the directory nor the seed can be created.
+		parent := filepath.Join(t.TempDir(), "file")
+		require.NoError(t, os.WriteFile(parent, nil, 0o600))
+		seedPath := filepath.Join(parent, mcpSessionEncryptionSeedFile)
+		var stderr bytes.Buffer
+		seed := mcpSessionSeedForRun(seedPath, &stderr)
+		require.NotEmpty(t, seed)
+		require.NotEqual(t, "default-insecure-seed", seed)
+		require.Contains(t, stderr.String(), "failed to save the MCP session encryption seed")
+		require.Contains(t, stderr.String(), mcpSessionEncryptionSeedEnvVar)
+		require.NoFileExists(t, seedPath)
+	})
 }
+
+func Test_fileIDSeedForRun(t *testing.T) {
+	t.Run("generated and saved when missing, then reused", func(t *testing.T) {
+		// The config home does not exist yet: it is created.
+		seedPath := filepath.Join(t.TempDir(), "aigw", fileIDEncryptionSeedFile)
+		var stderr bytes.Buffer
+		seed := fileIDSeedForRun(seedPath, &stderr)
+		require.NotEmpty(t, seed)
+		require.Empty(t, stderr.String())
+		raw, err := os.ReadFile(seedPath)
+		require.NoError(t, err)
+		require.Equal(t, seed, strings.TrimSpace(string(raw)))
+		info, err := os.Stat(seedPath)
+		require.NoError(t, err)
+		require.Equal(t, os.FileMode(0o600), info.Mode().Perm())
+
+		require.Equal(t, seed, fileIDSeedForRun(seedPath, &stderr), "later runs reuse the saved seed")
+		require.Empty(t, stderr.String())
+	})
+
+	t.Run("empty file is regenerated", func(t *testing.T) {
+		seedPath := filepath.Join(t.TempDir(), fileIDEncryptionSeedFile)
+		require.NoError(t, os.WriteFile(seedPath, []byte(" \n"), 0o600))
+		seed := fileIDSeedForRun(seedPath, io.Discard)
+		require.NotEmpty(t, seed)
+		raw, err := os.ReadFile(seedPath)
+		require.NoError(t, err)
+		require.Equal(t, seed, strings.TrimSpace(string(raw)))
+	})
+
+	t.Run("concurrent runs agree on a single seed", func(t *testing.T) {
+		seedPath := filepath.Join(t.TempDir(), "aigw", fileIDEncryptionSeedFile)
+		const runs = 20
+		seeds := make([]string, runs)
+		var wg sync.WaitGroup
+		for i := range runs {
+			wg.Go(func() { seeds[i] = fileIDSeedForRun(seedPath, io.Discard) })
+		}
+		wg.Wait()
+		raw, err := os.ReadFile(seedPath)
+		require.NoError(t, err)
+		for _, seed := range seeds {
+			require.Equal(t, strings.TrimSpace(string(raw)), seed)
+		}
+		entries, err := os.ReadDir(filepath.Dir(seedPath))
+		require.NoError(t, err)
+		var names []string
+		for _, e := range entries {
+			names = append(names, e.Name())
+		}
+		require.ElementsMatch(t, []string{fileIDEncryptionSeedFile, fileIDEncryptionSeedFile + ".lock"}, names,
+			"temporary files are removed")
+	})
+
+	t.Run("concurrent runs agree on a single seed replacing an empty file", func(t *testing.T) {
+		seedPath := filepath.Join(t.TempDir(), fileIDEncryptionSeedFile)
+		require.NoError(t, os.WriteFile(seedPath, nil, 0o600))
+		const runs = 20
+		seeds := make([]string, runs)
+		var wg sync.WaitGroup
+		for i := range runs {
+			wg.Go(func() { seeds[i] = fileIDSeedForRun(seedPath, io.Discard) })
+		}
+		wg.Wait()
+		raw, err := os.ReadFile(seedPath)
+		require.NoError(t, err)
+		for _, seed := range seeds {
+			require.Equal(t, strings.TrimSpace(string(raw)), seed)
+		}
+	})
+
+	t.Run("unwritable location still returns a seed", func(t *testing.T) {
+		// The parent of the seed path is a regular file, so neither the directory nor the seed can be created.
+		parent := filepath.Join(t.TempDir(), "file")
+		require.NoError(t, os.WriteFile(parent, nil, 0o600))
+		seedPath := filepath.Join(parent, fileIDEncryptionSeedFile)
+		var stderr bytes.Buffer
+		seed := fileIDSeedForRun(seedPath, &stderr)
+		require.NotEmpty(t, seed)
+		require.Contains(t, stderr.String(), "failed to save the Files/Batch API id encryption seed")
+		require.NoFileExists(t, seedPath)
+	})
+}
