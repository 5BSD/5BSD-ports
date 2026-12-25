--- cmd/aigw/main_test.go.orig
+++ cmd/aigw/main_test.go
@@ -135,12 +135,32 @@
       --runtime-dir=STRING    Ephemeral runtime files directory. Defaults to
                               /tmp/aigw-$UID ($AIGW_RUNTIME_DIR)
 
+      --rate-limit-redis-url=STRING
+                              Enable the managed global rate-limit service with
+                              this Redis IP:port ($AIGW_RATELIMIT_REDIS_URL).
+      --rate-limit-timeout=DURATION
+                              Longest time a request waits for the rate-limit
+                              service. Defaults to 1s ($AIGW_RATELIMIT_TIMEOUT).
+      --[no-]rate-limit-fail-open
+                              Pass requests the rate-limit service
+                              cannot decide instead of refusing them
+                              ($AIGW_RATELIMIT_FAIL_OPEN).
       --debug                 Enable debug logging emitted to stderr
                               ($AIGW_DEBUG).
+      --admin-address="127.0.0.1"
+                              Address the admin server listens on. Empty means
+                              every address.
       --admin-port=1064       HTTP port for the admin server (serves /metrics
                               and /health endpoints).
       --mcp-config=STRING     Path to MCP servers configuration file.
       --mcp-json=STRING       JSON string of MCP servers configuration.
+      --listen-address="127.0.0.1"
+                              IP address the gateway listens on. Defaults to
+                              loopback, so only this machine can use the gateway
+                              and the credentials it holds. Use 0.0.0.0 to
+                              accept connections from other machines or from
+                              outside a container (e.g. Docker port publishing)
+                              ($AIGW_LISTEN_ADDRESS).
       --run-id=STRING         Run identifier for this invocation. Defaults to
                               timestamp-based ID or $AIGW_RUN_ID. Use '0' for
                               Docker/Kubernetes ($AIGW_RUN_ID).
@@ -152,8 +172,35 @@
                               encryption key derivation.
 `,
 			expPanicCode: ptr.To(0),
+		},
+		{
+			name: "run listens on loopback by default",
+			args: []string{"run"},
+			env:  map[string]string{"OPENAI_API_KEY": "dummy-key"},
+			rf: func(_ context.Context, c *cmdRun, _ *runOpts, _, _ io.Writer) error {
+				require.Equal(t, "127.0.0.1", c.ListenAddress)
+				return nil
+			},
+		},
+		{
+			name: "run listen address from flag",
+			args: []string{"run", "--listen-address", "0.0.0.0"},
+			env:  map[string]string{"OPENAI_API_KEY": "dummy-key"},
+			rf: func(_ context.Context, c *cmdRun, _ *runOpts, _, _ io.Writer) error {
+				require.Equal(t, "0.0.0.0", c.ListenAddress)
+				return nil
+			},
 		},
 		{
+			name: "run listen address from env",
+			args: []string{"run"},
+			env:  map[string]string{"OPENAI_API_KEY": "dummy-key", "AIGW_LISTEN_ADDRESS": "::1"},
+			rf: func(_ context.Context, c *cmdRun, _ *runOpts, _, _ io.Writer) error {
+				require.Equal(t, "::1", c.ListenAddress)
+				return nil
+			},
+		},
+		{
 			name: "run with path",
 			args: []string{"run", "./path"},
 			rf: func(_ context.Context, c *cmdRun, _ *runOpts, _, _ io.Writer) error {
@@ -487,3 +534,28 @@
 		})
 	}
 }
+
+func TestCmdRun_ValidateListenAddress(t *testing.T) {
+	t.Setenv("OPENAI_API_KEY", "sk-test")
+	for _, tt := range []struct {
+		address, expected, expectedError string
+	}{
+		{address: "", expected: "127.0.0.1"},
+		{address: "127.0.0.1", expected: "127.0.0.1"},
+		{address: "::1", expected: "::1"},
+		{address: "0.0.0.0", expected: "0.0.0.0"},
+		{address: "localhost", expectedError: `invalid listen-address "localhost": must be an IP address`},
+		{address: "1.2.3.4:1975", expectedError: `invalid listen-address "1.2.3.4:1975": must be an IP address`},
+	} {
+		t.Run(tt.address, func(t *testing.T) {
+			cmd := cmdRun{ListenAddress: tt.address, RunID: "test-run-id", dirs: newTempDirectories(t)}
+			err := cmd.Validate()
+			if tt.expectedError != "" {
+				require.EqualError(t, err, tt.expectedError)
+				return
+			}
+			require.NoError(t, err)
+			require.Equal(t, tt.expected, cmd.ListenAddress)
+		})
+	}
+}
