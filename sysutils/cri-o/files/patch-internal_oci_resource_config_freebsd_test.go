--- /dev/null
+++ internal/oci/resource_config_freebsd_test.go
@@ -0,0 +1,150 @@
+//go:build freebsd
+
+package oci
+
+import (
+	"encoding/json"
+	"os"
+	"path/filepath"
+	"reflect"
+	"testing"
+)
+
+func TestPersistCPUSetPreservesConfig(t *testing.T) {
+	path := filepath.Join(t.TempDir(), "config.json")
+	original := `{"ociVersion":"1.2.0","process":{"args":["sleep","600"]},"annotations":{"test":"retained"},"unknown":{"large":18446744073709551615},"linux":{"resources":{"cpu":{"cpus":"0","shares":42},"memory":{"limit":123}},"namespaces":[{"type":"network"}]}}`
+	if err := os.WriteFile(path, []byte(original), 0640); err != nil {
+		t.Fatal(err)
+	}
+	// Establish the fixture mode explicitly; package builds use umask 077.
+	if err := os.Chmod(path, 0640); err != nil {
+		t.Fatal(err)
+	}
+	for _, cpus := range []string{"1", "0-1", "0"} {
+		if err := persistCPUSetConfig(path, cpus); err != nil {
+			t.Fatal(err)
+		}
+		data, err := os.ReadFile(path)
+		if err != nil {
+			t.Fatal(err)
+		}
+		var got, want map[string]any
+		if err := json.Unmarshal(data, &got); err != nil {
+			t.Fatal(err)
+		}
+		if err := json.Unmarshal([]byte(original), &want); err != nil {
+			t.Fatal(err)
+		}
+		want["linux"].(map[string]any)["resources"].(map[string]any)["cpu"].(map[string]any)["cpus"] = cpus
+		if !reflect.DeepEqual(got, want) {
+			t.Fatalf("unrelated configuration changed: %s", data)
+		}
+		var raw map[string]json.RawMessage
+		if err := json.Unmarshal(data, &raw); err != nil {
+			t.Fatal(err)
+		}
+		if string(raw["unknown"]) != `{"large":18446744073709551615}` {
+			t.Fatalf("unknown value corrupted: %s", raw["unknown"])
+		}
+		info, err := os.Stat(path)
+		if err != nil {
+			t.Fatal(err)
+		}
+		if info.Mode().Perm() != 0640 {
+			t.Fatalf("mode changed: %v", info.Mode())
+		}
+	}
+	entries, err := os.ReadDir(filepath.Dir(path))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if len(entries) != 1 {
+		t.Fatalf("temporary files left: %v", entries)
+	}
+}
+
+func TestPersistCPUSetMissingSections(t *testing.T) {
+	for _, original := range []string{`{}`, `{"linux":{}}`, `{"linux":{"resources":{}}}`} {
+		t.Run(original, func(t *testing.T) {
+			path := filepath.Join(t.TempDir(), "config.json")
+			if err := os.WriteFile(path, []byte(original), 0600); err != nil {
+				t.Fatal(err)
+			}
+			if err := persistCPUSetConfig(path, "1"); err != nil {
+				t.Fatal(err)
+			}
+			data, err := os.ReadFile(path)
+			if err != nil {
+				t.Fatal(err)
+			}
+			var got struct {
+				Linux struct {
+					Resources struct{ CPU struct{ Cpus string } }
+				}
+			}
+			if err := json.Unmarshal(data, &got); err != nil {
+				t.Fatal(err)
+			}
+			if got.Linux.Resources.CPU.Cpus != "1" {
+				t.Fatalf("missing CPU placement: %s", data)
+			}
+		})
+	}
+}
+
+func TestPersistCPUSetRejectsInvalidConfig(t *testing.T) {
+	for _, original := range []string{`invalid`, `null`, `[]`, `{"linux":null}`, `{"linux":[]}`, `{"linux":{"resources":null}}`, `{"linux":{"resources":{"cpu":5}}}`} {
+		t.Run(original, func(t *testing.T) {
+			path := filepath.Join(t.TempDir(), "config.json")
+			if err := os.WriteFile(path, []byte(original), 0600); err != nil {
+				t.Fatal(err)
+			}
+			if err := persistCPUSetConfig(path, "1"); err == nil {
+				t.Fatal("accepted malformed configuration")
+			}
+			data, err := os.ReadFile(path)
+			if err != nil {
+				t.Fatal(err)
+			}
+			if string(data) != original {
+				t.Fatal("failed update changed configuration")
+			}
+		})
+	}
+}
+
+func TestPersistCPUSetNoopAndInvalidInput(t *testing.T) {
+	path := filepath.Join(t.TempDir(), "missing")
+	if err := persistCPUSetConfig(path, ""); err != nil {
+		t.Fatal(err)
+	}
+	if _, err := os.Stat(path); !os.IsNotExist(err) {
+		t.Fatalf("no-op created a file: %v", err)
+	}
+	if err := persistCPUSetConfig(path, "1"); err == nil {
+		t.Fatal("missing configuration accepted")
+	}
+	if err := os.WriteFile(path, []byte(`{}`), 0600); err != nil {
+		t.Fatal(err)
+	}
+	if err := persistCPUSetConfig(path, "invalid"); err == nil {
+		t.Fatal("invalid CPU list accepted")
+	}
+	data, err := os.ReadFile(path)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if string(data) != `{}` {
+		t.Fatal("invalid CPU list changed file")
+	}
+	link := path + ".link"
+	if err := os.Symlink(path, link); err != nil {
+		t.Fatal(err)
+	}
+	if err := persistCPUSetConfig(link, "1"); err == nil {
+		t.Fatal("symlink accepted")
+	}
+	if err := persistCPUSetConfig(filepath.Dir(path), "1"); err == nil {
+		t.Fatal("directory accepted")
+	}
+}
