--- cmd/aigw/main_test.go.orig
+++ cmd/aigw/main_test.go
@@ -135,8 +135,21 @@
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
