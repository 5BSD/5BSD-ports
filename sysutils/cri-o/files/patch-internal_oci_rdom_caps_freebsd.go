--- /dev/null
+++ internal/oci/rdom_caps_freebsd.go
@@ -0,0 +1,66 @@
+package oci
+
+import (
+	"context"
+	"sync"
+
+	"github.com/cri-o/cri-o/internal/log"
+)
+
+// rdomCapCPUBandwidth is RDOM_CAP_CPU_BANDWIDTH of sys/rdom.h.
+const rdomCapCPUBandwidth uint64 = 0x1
+const rdomCapMemory uint64 = 0x4
+
+// capsFromRDOMFeatures decides per control: a limit is enforced only if the
+// runtime lists it AND the kernel the runtime runs on has the bit it needs
+// (per-bit gating).  A runtime without the key is an older runtime, and a
+// kernel without resource domains has no bits.
+func capsFromRDOMFeatures(f RDOMFeatures, present bool) RDOMCaps {
+	return RDOMCaps{
+		CPUQuota: present && f.Enforces("cpu.quota") && f.KernelHas(rdomCapCPUBandwidth),
+		MemoryLimit: present && f.Enforces("memory.limit") && f.KernelHas(rdomCapMemory),
+	}
+}
+
+var (
+	// probeRDOM is the runtime probe; tests replace it.
+	probeRDOM = probeRDOMRuntime
+
+	rdomCapsMu     sync.Mutex
+	rdomCapsByPath = map[string]RDOMCaps{}
+)
+
+// rdomCapsForPath probes the runtime once per process and path: the answer
+// changes only when the runtime or the kernel is replaced, which restarts
+// CRI-O (a downgrade between restarts is caught by ocijail itself, which
+// refuses what its kernel cannot apply).  A failed probe is not cached and
+// reports no capability, so a limit is rejected rather than accepted on a
+// guess.
+func rdomCapsForPath(ctx context.Context, path string) RDOMCaps {
+	rdomCapsMu.Lock()
+	caps, ok := rdomCapsByPath[path]
+	rdomCapsMu.Unlock()
+	if ok {
+		return caps
+	}
+	f, present, err := probeRDOM(ctx, path)
+	if err != nil {
+		log.Warnf(ctx, "Resource-domain probe of runtime %s failed; CPU limits stay rejected: %v", path, err)
+		return RDOMCaps{}
+	}
+	caps = capsFromRDOMFeatures(f, present)
+	rdomCapsMu.Lock()
+	rdomCapsByPath[path] = caps
+	rdomCapsMu.Unlock()
+	return caps
+}
+
+// RDOMCaps reports what the runtime of the given handler ("" is the default
+// handler) enforces through resource domains.
+func (r *Runtime) RDOMCaps(ctx context.Context, handler string) RDOMCaps {
+	rh, err := r.getRuntimeHandler(handler)
+	if err != nil || rh == nil || rh.RuntimePath == "" {
+		return RDOMCaps{}
+	}
+	return rdomCapsForPath(ctx, rh.RuntimePath)
+}
