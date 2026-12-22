--- cmd/aigw/main.go.orig
+++ cmd/aigw/main.go
@@ -43,12 +43,13 @@
 	}
 	// cmdRun corresponds to `aigw run` command.
 	cmdRun struct {
-		Debug     bool   `env:"AIGW_DEBUG" help:"Enable debug logging emitted to stderr."`
-		Path      string `arg:"" name:"path" optional:"" help:"Path to the AI Gateway configuration yaml file. Defaults to $AIGW_CONFIG_HOME/config.yaml if exists, otherwise optional when at least OPENAI_API_KEY, AZURE_OPENAI_API_KEY or ANTHROPIC_API_KEY is set." type:"path"`
-		AdminPort int    `help:"HTTP port for the admin server (serves /metrics and /health endpoints)." default:"1064"`
-		McpConfig string `name:"mcp-config" help:"Path to MCP servers configuration file." type:"path"`
-		McpJSON   string `name:"mcp-json" help:"JSON string of MCP servers configuration."`
-		RunID     string `name:"run-id" env:"AIGW_RUN_ID" help:"Run identifier for this invocation. Defaults to timestamp-based ID or $AIGW_RUN_ID. Use '0' for Docker/Kubernetes."`
+		RateLimitRedisURL string `name:"rate-limit-redis-url" env:"AIGW_RATELIMIT_REDIS_URL" help:"Enable the managed global rate-limit service using this Redis host:port (fail closed, 1s timeout)."`
+		Debug             bool   `env:"AIGW_DEBUG" help:"Enable debug logging emitted to stderr."`
+		Path              string `arg:"" name:"path" optional:"" help:"Path to the AI Gateway configuration yaml file. Defaults to $AIGW_CONFIG_HOME/config.yaml if exists, otherwise optional when at least OPENAI_API_KEY, AZURE_OPENAI_API_KEY or ANTHROPIC_API_KEY is set." type:"path"`
+		AdminPort         int    `help:"HTTP port for the admin server (serves /metrics and /health endpoints)." default:"1064"`
+		McpConfig         string `name:"mcp-config" help:"Path to MCP servers configuration file." type:"path"`
+		McpJSON           string `name:"mcp-json" help:"JSON string of MCP servers configuration."`
+		RunID             string `name:"run-id" env:"AIGW_RUN_ID" help:"Run identifier for this invocation. Defaults to timestamp-based ID or $AIGW_RUN_ID. Use '0' for Docker/Kubernetes."`
 
 		MCPSessionEncryptionIterations int `name:"mcp-session-encryption-iterations" help:"Number of iterations for MCP session encryption key derivation." default:"100000"`
 		FileIDEncryptionIterations     int `name:"file-id-encryption-iterations" help:"Number of iterations for Files/Batch API id encryption key derivation." default:"100000"`
