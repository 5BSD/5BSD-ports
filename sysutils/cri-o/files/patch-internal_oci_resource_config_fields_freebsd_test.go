--- /dev/null
+++ internal/oci/resource_config_resource_fields_freebsd_test.go
@@ -0,0 +1,94 @@
+//go:build freebsd
+
+package oci
+
+import (
+	"encoding/json"
+	"os"
+	"path/filepath"
+	"testing"
+
+	rspec "github.com/opencontainers/runtime-spec/specs-go"
+)
+
+func TestPersistOCIResourceConfigFields(t *testing.T) {
+	path := filepath.Join(t.TempDir(), "config.json")
+	original := `{"ociVersion":"1.2.0","annotations":{"keep":"yes"},"linux":{"resources":{"cpu":{"shares":42,"quota":100000,"period":100000},"memory":{"limit":67108864,"swap":-1}}}}`
+	if err := os.WriteFile(path, []byte(original), 0640); err != nil {
+		t.Fatal(err)
+	}
+	quota, period, limit := int64(25000), uint64(100000), int64(33554432)
+	resources := &rspec.LinuxResources{CPU: &rspec.LinuxCPU{Cpus: "1-2", Quota: &quota, Period: &period}, Memory: &rspec.LinuxMemory{Limit: &limit}}
+	if err := persistOCIResourceConfigAndAnnotations(path, resources, nil); err != nil {
+		t.Fatal(err)
+	}
+	data, err := os.ReadFile(path)
+	if err != nil {
+		t.Fatal(err)
+	}
+	var got struct {
+		Annotations map[string]string `json:"annotations"`
+		Linux       struct {
+			Resources struct {
+				CPU struct {
+					Shares uint64 `json:"shares"`
+					Cpus   string `json:"cpus"`
+					Quota  int64  `json:"quota"`
+					Period uint64 `json:"period"`
+				} `json:"cpu"`
+				Memory struct {
+					Limit int64 `json:"limit"`
+					Swap  int64 `json:"swap"`
+				} `json:"memory"`
+			} `json:"resources"`
+		} `json:"linux"`
+	}
+	if err := json.Unmarshal(data, &got); err != nil {
+		t.Fatal(err)
+	}
+	if got.Linux.Resources.CPU.Cpus != "1-2" || got.Linux.Resources.CPU.Quota != quota || got.Linux.Resources.CPU.Period != period || got.Linux.Resources.Memory.Limit != limit {
+		t.Fatalf("resource fields not persisted: %s", data)
+	}
+	if got.Linux.Resources.CPU.Shares != 42 || got.Linux.Resources.Memory.Swap != -1 || got.Annotations["keep"] != "yes" {
+		t.Fatalf("unrelated OCI fields changed: %s", data)
+	}
+}
+
+func TestPersistOCIResourceConfigLeavesAbsentFieldsAlone(t *testing.T) {
+	path := filepath.Join(t.TempDir(), "config.json")
+	original := `{"linux":{"resources":{"cpu":{"quota":100000,"period":100000},"memory":{"limit":67108864}}}}`
+	if err := os.WriteFile(path, []byte(original), 0600); err != nil {
+		t.Fatal(err)
+	}
+	if err := persistOCIResourceConfigAndAnnotations(path, &rspec.LinuxResources{CPU: &rspec.LinuxCPU{Shares: func() *uint64 { v := uint64(2); return &v }()}}, nil); err != nil {
+		t.Fatal(err)
+	}
+	data, err := os.ReadFile(path)
+	if err != nil {
+		t.Fatal(err)
+	}
+	// Only shares changes (review 1 L4: asserting "valid and changed" passed
+	// for any rewrite).
+	var got struct {
+		Linux struct {
+			Resources struct {
+				CPU struct {
+					Shares *uint64 `json:"shares"`
+					Quota  *int64  `json:"quota"`
+					Period *uint64 `json:"period"`
+				} `json:"cpu"`
+				Memory struct {
+					Limit *int64 `json:"limit"`
+				} `json:"memory"`
+			} `json:"resources"`
+		} `json:"linux"`
+	}
+	if err := json.Unmarshal(data, &got); err != nil {
+		t.Fatal(err)
+	}
+	r := got.Linux.Resources
+	if r.CPU.Shares == nil || *r.CPU.Shares != 2 || r.CPU.Quota == nil || *r.CPU.Quota != 100000 ||
+		r.CPU.Period == nil || *r.CPU.Period != 100000 || r.Memory.Limit == nil || *r.Memory.Limit != 67108864 {
+		t.Fatalf("absent fields changed or shares not written: %s", data)
+	}
+}
