--- /dev/null
+++ internal/oci/rdom_features_freebsd.go
@@ -0,0 +1,93 @@
+package oci
+
+import (
+	"context"
+	"encoding/json"
+	"fmt"
+	"os/exec"
+	"time"
+)
+
+// rdomFeaturesKey is the `ocijail features` annotation that names the runtime's
+// resource-domain client (E5-0).  Its value is itself JSON.
+const rdomFeaturesKey = "io.5bsd.resources.rdom"
+
+// rdomFeaturesVersion is the only version of the key this CRI-O understands.
+const rdomFeaturesVersion = 1
+
+// RDOMFeatures is what a runtime reports under rdomFeaturesKey.  Nothing here
+// enables a limit: Enforce lists the resource controls the runtime applies
+// through resource domains, and is empty until the slices that apply them.
+type RDOMFeatures struct {
+	Version         int      `json:"version"`
+	Client          []string `json:"client"`
+	Enforce         []string `json:"enforce"`
+	Ignored         []string `json:"ignored"`
+	ReadbackVersion int      `json:"readback_version"`
+	// KernelFeatures is the runtime host's kern.rdom.features, nil when the
+	// kernel has no resource domains.
+	KernelFeatures *uint64 `json:"kernel_features"`
+}
+
+func containsString(list []string, want string) bool {
+	for _, s := range list {
+		if s == want {
+			return true
+		}
+	}
+	return false
+}
+
+// HasClient reports whether the runtime offers the named client operation
+// (for example "resources", "rdom-sweep", "readback", "stop_requested").
+func (f RDOMFeatures) HasClient(name string) bool { return containsString(f.Client, name) }
+
+// Enforces reports whether the runtime applies the named control (for example
+// "cpu.quota", "memory.limit") through resource domains.
+func (f RDOMFeatures) Enforces(name string) bool { return containsString(f.Enforce, name) }
+
+// KernelHas reports whether the runtime's kernel advertises every bit of mask.
+// A kernel without resource domains has none.
+func (f RDOMFeatures) KernelHas(mask uint64) bool {
+	return f.KernelFeatures != nil && *f.KernelFeatures&mask == mask
+}
+
+// parseRDOMFeatures decodes the output of `ocijail features`.  A runtime that
+// does not carry the key is an older runtime, not an error: present is false.
+// A key that is present but malformed, or of another version, is an error:
+// never accepted on a guess.
+func parseRDOMFeatures(data []byte) (f RDOMFeatures, present bool, err error) {
+	var features struct {
+		Annotations map[string]json.RawMessage `json:"annotations"`
+	}
+	if err := json.Unmarshal(data, &features); err != nil {
+		return f, false, fmt.Errorf("decode runtime features: %w", err)
+	}
+	raw, ok := features.Annotations[rdomFeaturesKey]
+	if !ok {
+		return f, false, nil
+	}
+	var text string
+	if err := json.Unmarshal(raw, &text); err != nil {
+		return f, true, fmt.Errorf("runtime feature %s is not a string: %w", rdomFeaturesKey, err)
+	}
+	if err := json.Unmarshal([]byte(text), &f); err != nil {
+		return f, true, fmt.Errorf("decode runtime feature %s: %w", rdomFeaturesKey, err)
+	}
+	if f.Version != rdomFeaturesVersion {
+		return RDOMFeatures{}, true, fmt.Errorf("runtime feature %s has version %d, want %d", rdomFeaturesKey, f.Version, rdomFeaturesVersion)
+	}
+	return f, true, nil
+}
+
+// probeRDOMRuntime runs `<runtime> features` and parses the resource-domain key.
+// It only reports: no caller turns the result into a limit in this slice.
+func probeRDOMRuntime(ctx context.Context, path string) (RDOMFeatures, bool, error) {
+	ctx, cancel := context.WithTimeout(ctx, 10*time.Second)
+	defer cancel()
+	data, err := exec.CommandContext(ctx, path, "features").Output()
+	if err != nil {
+		return RDOMFeatures{}, false, fmt.Errorf("query runtime resource domains: %w", err)
+	}
+	return parseRDOMFeatures(data)
+}
