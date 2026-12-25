--- cmd/aigw/main.go.orig
+++ cmd/aigw/main.go
@@ -43,13 +43,18 @@
 	}
 	// cmdRun corresponds to `aigw run` command.
 	cmdRun struct {
-		Debug     bool   `env:"AIGW_DEBUG" help:"Enable debug logging emitted to stderr."`
-		Path      string `arg:"" name:"path" optional:"" help:"Path to the AI Gateway configuration yaml file. Defaults to $AIGW_CONFIG_HOME/config.yaml if exists, otherwise optional when at least OPENAI_API_KEY, AZURE_OPENAI_API_KEY or ANTHROPIC_API_KEY is set." type:"path"`
-		AdminPort int    `help:"HTTP port for the admin server (serves /metrics and /health endpoints)." default:"1064"`
-		McpConfig string `name:"mcp-config" help:"Path to MCP servers configuration file." type:"path"`
-		McpJSON   string `name:"mcp-json" help:"JSON string of MCP servers configuration."`
-		RunID     string `name:"run-id" env:"AIGW_RUN_ID" help:"Run identifier for this invocation. Defaults to timestamp-based ID or $AIGW_RUN_ID. Use '0' for Docker/Kubernetes."`
+		RateLimitRedisURL string        `name:"rate-limit-redis-url" env:"AIGW_RATELIMIT_REDIS_URL" help:"Enable the managed global rate-limit service with this Redis IP:port."`
+		RateLimitTimeout  time.Duration `name:"rate-limit-timeout" env:"AIGW_RATELIMIT_TIMEOUT" default:"1s" placeholder:"DURATION" help:"Longest time a request waits for the rate-limit service. Defaults to 1s."`
+		RateLimitFailOpen bool          `name:"rate-limit-fail-open" env:"AIGW_RATELIMIT_FAIL_OPEN" negatable:"" help:"Pass requests the rate-limit service cannot decide instead of refusing them."`
 
+		Debug        bool   `env:"AIGW_DEBUG" help:"Enable debug logging emitted to stderr."`
+		Path         string `arg:"" name:"path" optional:"" help:"Path to the AI Gateway configuration yaml file. Defaults to $AIGW_CONFIG_HOME/config.yaml if exists, otherwise optional when at least OPENAI_API_KEY, AZURE_OPENAI_API_KEY or ANTHROPIC_API_KEY is set." type:"path"`
+		AdminAddress string `name:"admin-address" help:"Address the admin server listens on. Empty means every address." default:"127.0.0.1"`
+		AdminPort    int    `help:"HTTP port for the admin server (serves /metrics and /health endpoints)." default:"1064"`
+		McpConfig    string `name:"mcp-config" help:"Path to MCP servers configuration file." type:"path"`
+		McpJSON      string `name:"mcp-json" help:"JSON string of MCP servers configuration."`
+		RunID        string `name:"run-id" env:"AIGW_RUN_ID" help:"Run identifier for this invocation. Defaults to timestamp-based ID or $AIGW_RUN_ID. Use '0' for Docker/Kubernetes."`
+
 		MCPSessionEncryptionIterations int `name:"mcp-session-encryption-iterations" help:"Number of iterations for MCP session encryption key derivation." default:"100000"`
 		FileIDEncryptionIterations     int `name:"file-id-encryption-iterations" help:"Number of iterations for Files/Batch API id encryption key derivation." default:"100000"`
 
@@ -127,6 +132,10 @@
 	if c.McpConfig != "" && c.McpJSON != "" {
 		return fmt.Errorf("mcp-config and mcp-json are mutually exclusive")
 	}
+	// Envoy Gateway reads a timeout that is not positive as "use the default".
+	if c.RateLimitRedisURL != "" && c.RateLimitTimeout <= 0 {
+		return fmt.Errorf("rate-limit-timeout must be positive, not %s", c.RateLimitTimeout)
+	}
 	if c.Path == "" && os.Getenv("OPENAI_API_KEY") == "" && os.Getenv("AZURE_OPENAI_API_KEY") == "" && os.Getenv("ANTHROPIC_API_KEY") == "" && c.McpConfig == "" && c.McpJSON == "" {
 		return fmt.Errorf("you must supply at least OPENAI_API_KEY, AZURE_OPENAI_API_KEY, ANTHROPIC_API_KEY, or a config file path")
 	}
