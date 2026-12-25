--- src/settings/settings_test.go.orig	1979-11-30 00:00:00 UTC
+++ src/settings/settings_test.go
@@ -175,3 +175,20 @@ func TestWeekRateLimitResetDay_InvalidPanics(t *testing.T) {
 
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
