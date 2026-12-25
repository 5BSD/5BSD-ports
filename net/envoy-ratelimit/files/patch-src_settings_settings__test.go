--- src/settings/settings_test.go.orig
+++ src/settings/settings_test.go
@@ -175,3 +175,20 @@
 
 	assert.Panics(t, func() { NewSettings() })
 }
+
+func TestDebugEnabled_Default(t *testing.T) {
+	os.Unsetenv("DEBUG_ENABLED")
+
+	settings := NewSettings()
+
+	assert.True(t, settings.DebugEnabled)
+}
+
+func TestDebugEnabled_Disabled(t *testing.T) {
+	os.Setenv("DEBUG_ENABLED", "false")
+	defer os.Unsetenv("DEBUG_ENABLED")
+
+	settings := NewSettings()
+
+	assert.False(t, settings.DebugEnabled)
+}
