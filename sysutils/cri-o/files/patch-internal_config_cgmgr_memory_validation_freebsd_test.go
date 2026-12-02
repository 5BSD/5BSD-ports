--- /dev/null
+++ internal/config/cgmgr/memory_validation_freebsd_test.go
@@ -0,0 +1,33 @@
+package cgmgr
+
+import (
+	"strings"
+	"testing"
+)
+
+func TestVerifyMemoryIsEnough(t *testing.T) {
+	tests := []struct {
+		name, wantError string
+		limit, minimum int64
+	}{
+		{name: "below minimum", limit: 100, minimum: 200, wantError: "set memory limit 100 too low; should be at least 200 bytes"},
+		{name: "equal to minimum", limit: 200, minimum: 200},
+		{name: "above minimum", limit: 201, minimum: 200},
+		{name: "unlimited", limit: 0, minimum: 200},
+		{name: "negative nonzero limit", limit: -1, minimum: 200, wantError: "set memory limit -1 too low; should be at least 200 bytes"},
+	}
+	for _, tt := range tests {
+		t.Run(tt.name, func(t *testing.T) {
+			err := VerifyMemoryIsEnough(tt.limit, tt.minimum)
+			if tt.wantError == "" {
+				if err != nil {
+					t.Fatalf("VerifyMemoryIsEnough(%d, %d) returned unexpected error: %v", tt.limit, tt.minimum, err)
+				}
+				return
+			}
+			if err == nil || !strings.Contains(err.Error(), tt.wantError) {
+				t.Fatalf("VerifyMemoryIsEnough(%d, %d) error = %v, want containing %q", tt.limit, tt.minimum, err, tt.wantError)
+			}
+		})
+	}
+}
