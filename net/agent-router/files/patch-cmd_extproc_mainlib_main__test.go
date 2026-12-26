--- cmd/extproc/mainlib/main_test.go.orig
+++ cmd/extproc/mainlib/main_test.go
@@ -315,6 +315,21 @@
 	require.ErrorIs(t, err, os.ErrNotExist, "expected the stale socket file to be removed")
 }
 
+func TestAdminListenAddress(t *testing.T) {
+	for _, tt := range []struct {
+		args     []string
+		expected string
+	}{
+		{nil, ":1064"},
+		{[]string{"-adminAddress", "127.0.0.1"}, "127.0.0.1:1064"},
+		{[]string{"-adminAddress", "::1", "-adminPort", "9000"}, "[::1]:9000"},
+	} {
+		flags, err := parseAndValidateFlags(append([]string{"-configBundlePath", "/path/to/config-bundle"}, tt.args...))
+		require.NoError(t, err)
+		require.Equal(t, tt.expected, adminListenAddress(flags.adminAddress, flags.adminPort))
+	}
+}
+
 // TestExtProcStartupMessage ensures other programs can rely on the startup message to STDERR.
 func TestExtProcStartupMessage(t *testing.T) {
 	// Create a temporary config bundle.
