--- vendor/github.com/envoyproxy/gateway/internal/cmd/certgen.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/cmd/certgen.go
@@ -72,6 +72,12 @@
 	}
 	log := cfg.Logger
 
+	// Local certificates serve the host provider, whose managed processes connect
+	// over localhost, a name the Kubernetes provider's certificates lack.
+	if local {
+		cfg.EnvoyGateway.Provider = &egv1a1.EnvoyGatewayProvider{Type: egv1a1.ProviderTypeCustom}
+	}
+
 	certs, err := crypto.GenerateCerts(cfg)
 	if err != nil {
 		return fmt.Errorf("failed to generate certificates: %w", err)
