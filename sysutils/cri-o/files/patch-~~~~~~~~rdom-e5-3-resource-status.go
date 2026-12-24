--- /dev/null
+++ internal/oci/resource_rdom_readback_freebsd.go
@@ -0,0 +1,97 @@
+package oci
+
+import (
+	"bytes"
+	"context"
+	"encoding/json"
+	"fmt"
+	"io"
+	"os/exec"
+	"time"
+
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+// rdomResourcesReadback is the stable subset CRI needs from ocijail resources.
+type rdomResourcesReadback struct {
+	CPU struct {
+		QuotaUS  *int64  `json:"quota_us"`
+		PeriodUS *uint64 `json:"period_us"`
+	} `json:"cpu"`
+	Memory struct {
+		LimitBytes     *int64  `json:"limit"`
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
+// rdomResourcesArgs is the command line of the readback: the handler's runtime
+// root first, as every other runtime command CRI-O runs.
+func rdomResourcesArgs(t rdomTarget, id string) []string {
+	return []string{rootFlag, t.root, "resources", id}
+}
+
+// rdomReadbackTimeout bounds one readback: it takes the container's state lock
+// briefly and makes three ioctls; the bound is for a runtime that hangs.
+const rdomReadbackTimeout = 10 * time.Second
+
+func readRDOMResources(t rdomTarget, id string) (rdomResourcesReadback, error) {
+	ctx, cancel := context.WithTimeout(context.Background(), rdomReadbackTimeout)
+	defer cancel()
+	output, err := exec.CommandContext(ctx, t.path, rdomResourcesArgs(t, id)...).Output()
+	if err != nil {
+		return rdomResourcesReadback{}, fmt.Errorf("read ocijail resource status for %s: %w", id, err)
+	}
+	return parseRDOMResources(output)
+}
+
+// applyRDOMReadback fills the CRI status resources from the readback.  CRI's
+// MemoryLimitInBytes 0 is "unset"; the readback's -1 (no limit) maps to it
+// (review 1 L7), never to a negative limit.
+func applyRDOMReadback(l *types.LinuxContainerResources, rb rdomResourcesReadback) error {
+	if rb.CPU.QuotaUS != nil {
+		l.CpuQuota = *rb.CPU.QuotaUS
+	}
+	if rb.CPU.PeriodUS != nil {
+		if *rb.CPU.PeriodUS > 1_000_000 {
+			return fmt.Errorf("ocijail returned an invalid CPU period: %d", *rb.CPU.PeriodUS)
+		}
+		l.CpuPeriod = int64(*rb.CPU.PeriodUS)
+	}
+	if rb.Memory.LimitBytes != nil {
+		if *rb.Memory.LimitBytes > 0 {
+			l.MemoryLimitInBytes = *rb.Memory.LimitBytes
+		} else {
+			l.MemoryLimitInBytes = 0
+		}
+	}
+	return nil
+}
+
+// memoryStatusFromReadback is the committed bytes and the finite limit (nil
+// when unlimited) of a readback.
+func memoryStatusFromReadback(rb rdomResourcesReadback) (committed uint64, limit *uint64, err error) {
+	if rb.Memory.CommittedBytes == nil {
+		return 0, nil, fmt.Errorf("ocijail memory readback lacks committed bytes")
+	}
+	if rb.Memory.LimitBytes != nil && *rb.Memory.LimitBytes > 0 {
+		finite := uint64(*rb.Memory.LimitBytes)
+		limit = &finite
+	}
+	return *rb.Memory.CommittedBytes, limit, nil
+}
