--- server/container_update_resources.go
+++ server/container_update_resources.go
@@ -122,7 +122,7 @@
 
 	for _, env := range c.Spec().Process.Env {
 		keyAndValue := strings.Split(env, "=")
-		if keyAndValue[0] == sharedCPUsEnvVar {
+		if len(keyAndValue) > 1 && keyAndValue[0] == sharedCPUsEnvVar {
 			sharedCpus = keyAndValue[1]
 		}
 	}
