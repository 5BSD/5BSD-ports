--- cmd/aigw/run.go.orig
+++ cmd/aigw/run.go
@@ -48,6 +48,9 @@
 //
 //go:embed envoy-gateway-config.yaml
 var envoyGatewayConfigTemplate string
+
+// Set by the 5BSD port so func-e uses the packaged Envoy binary.
+var envoyBinaryPath = "envoy"
 
 const (
 	substitutionEnvAnnotationPrefix  = "substitution.aigw.run/env/"
@@ -128,9 +131,26 @@
 	// Write the Envoy Gateway config which points to the resourcesDir to tell Envoy Gateway where to find the resources.
 	resourcesDir := filepath.Dir(o.egResourcesPath)
 	debugLogger.Info("Writing Envoy Gateway config", "path", o.egConfigPath)
-	err = os.WriteFile(o.egConfigPath, []byte(strings.ReplaceAll(
-		envoyGatewayConfigTemplate, "PLACEHOLDER_TMPDIR", resourcesDir),
-	), 0o600)
+	gatewayConfig := strings.ReplaceAll(envoyGatewayConfigTemplate, "PLACEHOLDER_TMPDIR", resourcesDir)
+	if c.RateLimitRedisURL != "" {
+		// Marshal the URL as data; never interpolate it into YAML syntax.
+		timeout := gwapiv1.Duration("1s")
+		rateLimitConfig, marshalErr := yaml.Marshal(map[string]*egv1a1.RateLimit{
+			"rateLimit": {
+				Backend: egv1a1.RateLimitDatabaseBackend{
+					Type:  egv1a1.RedisBackendType,
+					Redis: &egv1a1.RateLimitRedisSettings{URL: &c.RateLimitRedisURL},
+				},
+				FailClosed: true,
+				Timeout:    &timeout,
+			},
+		})
+		if marshalErr != nil {
+			return fmt.Errorf("encode rate-limit configuration: %w", marshalErr)
+		}
+		gatewayConfig += "\n" + string(rateLimitConfig)
+	}
+	err = os.WriteFile(o.egConfigPath, []byte(gatewayConfig), 0o600)
 	if err != nil {
 		return fmt.Errorf("failed to write file %s: %w", o.egConfigPath, err)
 	}
@@ -248,6 +268,7 @@
 
 	// Override func-e XDG paths to use aigw's directories and add startup hook
 	overrides := []api.RunOption{
+		api.EnvoyPath(envoyBinaryPath),
 		api.EnvoyOut(stdout),
 		api.EnvoyErr(stderr),
 		// func-e will use these paths instead of its defaults
