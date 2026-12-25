--- vendor/github.com/envoyproxy/gateway/internal/envoygateway/config/loader/configloader.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/envoygateway/config/loader/configloader.go
@@ -8,6 +8,7 @@
 import (
 	"context"
 	"io"
+	"os"
 	"sync"
 
 	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
@@ -88,9 +89,15 @@
 					r.logger.Error(err, "failed to apply EnvoyGateway config defaults")
 					continue
 				}
+				hostSettings, err := config.LoadHostSettings(eg, os.LookupEnv)
+				if err != nil {
+					r.logger.Error(err, "failed to load host settings")
+					continue
+				}
 
 				r.cfgMu.Lock()
 				r.cfg.EnvoyGateway = eg
+				r.cfg.Host = hostSettings
 				// update cfg logger
 				r.cfg.Logger = logging.NewLogger(logOut, eg.Logging)
 				r.cfgMu.Unlock()
