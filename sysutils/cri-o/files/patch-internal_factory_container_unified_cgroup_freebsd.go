--- internal/factory/container/container.go
+++ internal/factory/container/container.go
@@ -548,6 +548,9 @@ func (c *container) AddUnifiedResourcesFromAnnotations(annotationsMap map[string]string) error {
 	annotation, ok := v2.GetAnnotationValue(annotationsMap, annotationKey)
 	if !ok || annotation == "" {
 		return nil
 	}
+	if runtime.GOOS == "freebsd" {
+		return fmt.Errorf("unified cgroup resources are unsupported on FreeBSD")
+	}
 
 	if c.spec.Config.Linux == nil {
 		c.spec.Config.Linux = &rspec.Linux{}
