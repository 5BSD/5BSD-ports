--- site/docs/cli/run.md.orig
+++ site/docs/cli/run.md
@@ -175,6 +175,8 @@
 ```
 
 The gateway will be available at `http://localhost:1975/mcp`. Configure your MCP client to connect to this URL.
+The gateway adds the configured tokens to the requests it sends to the MCP servers, so it only accepts
+connections from your machine by default. See [Listen Address and Network Exposure](#listen-address-and-network-exposure).
 
 ### Using Inline JSON Configuration
 
@@ -249,11 +251,31 @@
 
 ### Admin Endpoints
 
-While running, `aigw` serves admin endpoints on port `1064` by default:
+While running, `aigw` serves admin endpoints on `127.0.0.1:1064` by default. Use `--admin-port` for another
+port and `--admin-address` for another address; an empty address listens on every address:
 
 - `/metrics`: Prometheus metrics endpoint for [LLM/AI metrics](../capabilities/observability/metrics.md)
 - `/health`: Health check endpoint that verifies the external processor is healthy
 
+### Global Rate Limiting
+
+`aigw run` can start the [Envoy rate limit service](https://github.com/envoyproxy/ratelimit) and use it for the
+global rate limits of `BackendTrafficPolicy` resources, including limits on token usage. The `envoy-ratelimit`
+program and a Redis server must already be installed; `aigw run` starts the program but not Redis.
+
+```shell
+aigw run --rate-limit-redis-url 127.0.0.1:6379 config.yaml
+```
+
+| Flag                     | Environment Variable       | Default | Purpose                                                  |
+| ------------------------ | -------------------------- | ------- | -------------------------------------------------------- |
+| `--rate-limit-redis-url` | `AIGW_RATELIMIT_REDIS_URL` | not set | Address of one Redis server. Enables the service.        |
+| `--rate-limit-timeout`   | `AIGW_RATELIMIT_TIMEOUT`   | `1s`    | Longest time a request waits for a decision.             |
+| `--rate-limit-fail-open` | `AIGW_RATELIMIT_FAIL_OPEN` | `false` | Pass requests that get no decision, not refuse them.     |
+
+The timeout is a whole number of milliseconds. `aigw run` exits with an error if the service cannot be started or
+stops while the gateway runs.
+
 ## OpenTelemetry
 
 Agent Router's router joins and records distributed traces when supplied
@@ -316,22 +338,59 @@
 
 ### Encryption seeds
 
-`aigw run` encrypts Files/Batch API ids and MCP session ids with keys derived from seeds. By default
-it uses a well-known public seed, which lets anyone decrypt and forge these ids. Set your own secret,
-randomly generated seeds with these environment variables:
+`aigw run` encrypts Files/Batch API ids and MCP session ids with keys derived from seeds. Set your own
+secret, randomly generated seeds with these environment variables:
 
 | Environment Variable               | Purpose                                                                  |
 | ---------------------------------- | ------------------------------------------------------------------------ |
 | `AIGW_FILE_ID_ENCRYPTION_SEED`     | Seed for [Files API](../capabilities/llm-integrations/files-api.md) ids. |
 | `AIGW_MCP_SESSION_ENCRYPTION_SEED` | Seed for MCP session ids. Used only when MCP is configured.              |
 
-The seeds are passed to the external processor through its configuration file, not its command line.
-The key derivation iterations are set with `--file-id-encryption-iterations` and
-`--mcp-session-encryption-iterations` (default `100000`). File ids issued under one seed stop working
-when the seed changes.
+When `AIGW_FILE_ID_ENCRYPTION_SEED` is not set, `aigw run` uses a random seed: the first run generates
+it and saves it to `~/.config/aigw/file-id-encryption-seed` (`$AIGW_CONFIG_HOME/file-id-encryption-seed`),
+readable only by your user, and later runs reuse it, so file and batch ids stay valid across restarts.
+Setting the environment variable overrides the saved seed. Deleting the file rotates the seed on the
+next run, which invalidates all previously issued file and batch ids. If the seed cannot be saved,
+`aigw run` prints a warning and uses a random seed for that run only.
 
+When `AIGW_MCP_SESSION_ENCRYPTION_SEED` is not set, `aigw run` likewise uses a random seed, saved to
+`~/.config/aigw/mcp-session-encryption-seed` (`$AIGW_CONFIG_HOME/mcp-session-encryption-seed`) and reused
+by later runs, so session ids issued by one run can still be read by the next. A session only survives a
+restart if its backend keeps it too: stdio MCP servers are started again on every run, so their sessions
+always end when `aigw run` stops. Deleting the file rotates the seed on the next run, which ends all
+existing MCP sessions. Never set it to a well-known value such as `default-insecure-seed`:
+anyone who knows the seed can decrypt and forge MCP session ids.
+
+The seeds are passed to the external processor through its configuration file, not its command line.
+The key derivation iterations are set with `--file-id-encryption-iterations` and
+`--mcp-session-encryption-iterations` (default `100000`). File ids and MCP sessions issued under one
+seed stop working when the seed changes.
+
 ## Configuration
 
+### Listen Address and Network Exposure
+
+`aigw run` has no client authentication: whoever can send requests to it can use your LLM providers and
+MCP servers with the API keys and tokens in your configuration. For this reason:
+
+- The gateway listens on `127.0.0.1` by default, so only clients on your machine can reach it.
+- Requests from web pages are rejected (`403`) unless the page is served from `localhost`, `127.0.0.1`
+  or `[::1]`. Browsers send an `Origin` header with these requests; clients such as SDKs, `curl`, and
+  MCP clients do not, and are not affected. This stops a website open in your browser from calling the
+  gateway, including through [DNS rebinding](https://en.wikipedia.org/wiki/DNS_rebinding).
+- When listening on a loopback address, requests whose `Host` header is not `localhost`, `127.0.0.1`,
+  `[::1]` or the listen address are also rejected.
+
+Use `--listen-address` (or `AIGW_LISTEN_ADDRESS`) to listen on another address, for example
+`--listen-address 0.0.0.0` to accept connections from other machines. Only do this on a trusted
+network: on an address other than loopback, the gateway serves your LLM providers and the configured
+MCP servers, with the API keys and tokens of your configuration, to any client that can reach the
+port. The `Origin` check still applies, so web pages are still rejected, but the `Host` check does not,
+so clients other than browsers are accepted whatever `Host` they send. The `aigw` container image sets `AIGW_LISTEN_ADDRESS=0.0.0.0`,
+because the gateway must listen on all interfaces of the container to be reachable through published
+ports. Publish the port on the loopback address of the host (`-p 127.0.0.1:1975:1975`) unless you want
+it reachable from other machines.
+
 ### File Locations
 
 `aigw run` uses the [XDG Base Directory Specification](https://specifications.freedesktop.org/basedir-spec/basedir-spec-latest.html) to organize files:
@@ -352,6 +411,8 @@
 | File Type                 | Purpose                                  | Path                                                             | Type    |
 | ------------------------- | ---------------------------------------- | ---------------------------------------------------------------- | ------- |
 | Default Config            | Configuration file location              | `${AIGW_CONFIG_HOME}/config.yaml`                                | CONFIG  |
+| File ID Encryption Seed   | Default Files/Batch API id seed          | `${AIGW_CONFIG_HOME}/file-id-encryption-seed`                    | CONFIG  |
+| MCP Encryption Seed       | Default MCP session id seed              | `${AIGW_CONFIG_HOME}/mcp-session-encryption-seed`                | CONFIG  |
 | Envoy Version Preference  | Selected Envoy version (via func-e)      | `${AIGW_CONFIG_HOME}/envoy-version`                              | CONFIG  |
 | Envoy Binaries            | Downloaded executables (via func-e)      | `${AIGW_DATA_HOME}/envoy-versions/{version}/bin/envoy`           | DATA    |
 | AIGW Logs                 | Gateway logs and stderr output           | `${AIGW_STATE_HOME}/runs/{runID}/aigw.log`                       | STATE   |
