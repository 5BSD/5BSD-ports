--- pkg/config/config.go.orig
+++ pkg/config/config.go
@@ -247,6 +247,7 @@
 // RuntimeHandler represents each item of the "crio.runtime.runtimes" TOML
 // config table.
 type RuntimeHandler struct {
+	RequiredImageOS   string `toml:"required_image_os,omitempty"`
 	RuntimeConfigPath string `toml:"runtime_config_path"`
 	RuntimePath       string `toml:"runtime_path"`
 	RuntimeType       string `toml:"runtime_type"`
@@ -1584,6 +1585,14 @@
 
 // ValidateRuntimes checks every runtime if its members are valid.
 func (c *RuntimeConfig) ValidateRuntimes() error {
+	for name, handler := range c.Runtimes {
+		if err := handler.ValidateRequiredImageOS(); err != nil {
+			return err
+		}
+		if handler.RequiredImageOS != "" && name == c.DefaultRuntime {
+			return fmt.Errorf("required_image_os cannot be default runtime")
+		}
+	}
 	var failedValidation []string
 
 	// Update the default runtime paths in all runtimes that are asking for inheritance
@@ -1929,6 +1938,9 @@
 
 // Validate checks if the whole runtime is valid.
 func (r *RuntimeHandler) Validate(name string) error {
+	if err := r.ValidateRequiredImageOS(); err != nil {
+		return err
+	}
 	if err := r.ValidateRuntimeType(name); err != nil {
 		return err
 	}
