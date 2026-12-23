--- /dev/null
+++ internal/oci/resource_rdom_readback_freebsd.go
@@ -0,0 +1,50 @@
+package oci
+
+import (
+	"context"
+	"encoding/json"
+	"fmt"
+	"io"
+	"os/exec"
+	"time"
+	"bytes"
+)
+
+// rdomResourcesReadback is the stable subset CRI needs from ocijail resources.
+type rdomResourcesReadback struct {
+	CPU struct {
+		QuotaUS *int64 `json:"quota_us"`
+		PeriodUS *uint64 `json:"period_us"`
+	} `json:"cpu"`
+	Memory struct {
+		LimitBytes *int64 `json:"limit"`
+		CommittedBytes *uint64 `json:"committed"`
+	} `json:"memory"`
+}
+
+func parseRDOMResources(data []byte) (rdomResourcesReadback, error) {
+	var out rdomResourcesReadback
+	dec := json.NewDecoder(bytes.NewReader(data))
+	if err := dec.Decode(&out); err != nil {
+		return out, fmt.Errorf("decode ocijail resource readback: %w", err)
+	}
+	var extra any
+	if err := dec.Decode(&extra); err != io.EOF {
+		if err == nil {
+			return out, fmt.Errorf("ocijail resource readback has trailing JSON")
+		}
+		return out, fmt.Errorf("decode trailing ocijail resource readback: %w", err)
+	}
+	return out, nil
+}
+
+func readRDOMResources(runtimePath, id string) (rdomResourcesReadback, error) {
+	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
+	defer cancel()
+	cmd := exec.CommandContext(ctx, runtimePath, "resources", id)
+	output, err := cmd.Output()
+	if err != nil {
+		return rdomResourcesReadback{}, fmt.Errorf("read ocijail resource status for %s: %w", id, err)
+	}
+	return parseRDOMResources(output)
+}
