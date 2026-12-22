--- vendor/github.com/envoyproxy/gateway/internal/cmd/certgen.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/cmd/certgen.go
@@ -72,6 +72,12 @@
 	}
 	log := cfg.Logger
 
+	// Local files serve the host provider's loopback xDS endpoints. Select
+	// that identity before generation; Kubernetes defaults omit localhost.
+	if local {
+		cfg.EnvoyGateway.Provider = &egv1a1.EnvoyGatewayProvider{Type: egv1a1.ProviderTypeCustom}
+	}
+
 	certs, err := crypto.GenerateCerts(cfg)
 	if err != nil {
 		return fmt.Errorf("failed to generate certificates: %w", err)
