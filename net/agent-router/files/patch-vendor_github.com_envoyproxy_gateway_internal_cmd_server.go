--- vendor/github.com/envoyproxy/gateway/internal/cmd/server.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/cmd/server.go
@@ -8,6 +8,7 @@
 import (
 	"context"
 	"io"
+	"os"
 
 	"github.com/spf13/cobra"
 
@@ -162,6 +163,9 @@
 		return nil, err
 	}
 	if err := config.ApplyEnvoyGatewaySchemaDefaults(cfg.EnvoyGateway); err != nil {
+		return nil, err
+	}
+	if cfg.Host, err = config.LoadHostSettings(cfg.EnvoyGateway, os.LookupEnv); err != nil {
 		return nil, err
 	}
 
