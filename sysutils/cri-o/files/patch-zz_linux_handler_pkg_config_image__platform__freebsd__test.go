--- /dev/null
+++ pkg/config/image_platform_freebsd_test.go
@@ -0,0 +1,62 @@
+package config
+
+import "testing"
+
+func imagePolicyConfig() *Config {
+	c := &Config{}
+	c.DefaultRuntime = "ocijail"
+	c.Runtimes = Runtimes{"ocijail": {}, "linux-jail": {RequiredImageOS: "linux", RuntimePath: "/usr/local/bin/ocijail"}}
+	return c
+}
+func TestRequiredImagePolicyHandlerValidation(t *testing.T) {
+	c := imagePolicyConfig()
+	for _, name := range []string{"", "ocijail", "linux-jail", "missing"} {
+		os, receipt, err := c.RequiredImagePolicy(name)
+		if name == "missing" {
+			if err == nil {
+				t.Fatal("missing accepted")
+			}
+			continue
+		}
+		if err != nil {
+			t.Fatal(err)
+		}
+		if (os == "linux" && receipt != "") != (name == "linux-jail") {
+			t.Fatal("wrong policy")
+		}
+	}
+	for _, mutate := range []func(*RuntimeHandler){
+		func(r *RuntimeHandler) { r.RequiredImageOS = "freebsd" },
+		func(r *RuntimeHandler) { r.RuntimePath = "" },
+		func(r *RuntimeHandler) { r.InheritDefaultRuntime = true },
+		func(r *RuntimeHandler) { r.PlatformRuntimePaths = map[string]string{"linux/amd64": "/other"} },
+		func(r *RuntimeHandler) { r.RuntimeType = "vm" },
+	} {
+		candidate := imagePolicyConfig()
+		mutate(candidate.Runtimes["linux-jail"])
+		if _, _, err := candidate.RequiredImagePolicy("linux-jail"); err == nil {
+			t.Fatal("unsafe handler accepted")
+		}
+	}
+	c.DefaultRuntime = "linux-jail"
+	if _, _, err := c.RequiredImagePolicy(""); err == nil {
+		t.Fatal("implicit policy accepted")
+	}
+}
+func TestRequiredImagePolicyReloadRejectsBeforeMutation(t *testing.T) {
+	for _, mutate := range []func(*Config){
+		func(c *Config) { delete(c.Runtimes, "linux-jail") },
+		func(c *Config) { c.Runtimes["linux-jail"].RequiredImageOS = "" },
+		func(c *Config) { c.Runtimes["linux-jail"].RuntimePath = "/changed" },
+		func(c *Config) { c.DefaultRuntime = "linux-jail" },
+	} {
+		old, next := imagePolicyConfig(), imagePolicyConfig()
+		mutate(next)
+		if err := old.ReloadRuntimes(next); err == nil {
+			t.Fatal("reload accepted")
+		}
+		if old.DefaultRuntime != "ocijail" || old.Runtimes["linux-jail"].RequiredImageOS != "linux" || old.Runtimes["linux-jail"].RuntimePath != "/usr/local/bin/ocijail" {
+			t.Fatal("failed reload mutated configuration")
+		}
+	}
+}
