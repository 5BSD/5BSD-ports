--- /dev/null
+++ internal/lib/sandbox/image_policy_freebsd_test.go
@@ -0,0 +1,51 @@
+package sandbox
+
+import (
+	types "k8s.io/cri-api/pkg/apis/runtime/v1"
+	"testing"
+	"time"
+)
+
+func TestRuntimeHandlerFinalizedBeforeSandboxPublication(t *testing.T) {
+	for _, late := range []bool{false, true} {
+		b := NewBuilder().(*sandboxBuilder)
+		b.SetID("sandbox")
+		b.SetName("sandbox")
+		b.SetCreatedAt(time.Now())
+		b.SetLogDir("log")
+		b.SetShmPath("shm")
+		b.SetNamespace("test")
+		b.SetKubeName("test")
+		b.SetMountLabel("")
+		b.SetProcessLabel("")
+		b.SetCgroupParent("")
+		b.SetPrivileged(false)
+		b.SetResolvPath("")
+		b.SetHostname("")
+		b.SetPortMappings(nil)
+		b.SetHostNetwork(false)
+		b.SetUsernsMode("")
+		b.SetPodLinuxOverhead(nil)
+		b.SetPodLinuxResources(nil)
+		if !late {
+			b.SetRuntimeHandler("linux-jail")
+		}
+		if err := b.SetCRISandbox("sandbox", nil, map[string]string{"user": "kept"}, &types.PodSandboxMetadata{}); err != nil {
+			t.Fatal(err)
+		}
+		if late {
+			b.SetRuntimeHandler("linux-jail")
+		}
+		sb, err := b.GetSandbox()
+		if err != nil {
+			t.Fatal(err)
+		}
+		// Inspect the published message before CRISandbox can change anything.
+		if sb.criSandbox.RuntimeHandler != "linux-jail" || sb.criSandbox.Annotations["user"] != "kept" {
+			t.Fatal("immutable metadata absent at publication")
+		}
+		if b.sandboxRef != nil || b.config != nil || b.validations != 0 {
+			t.Fatal("builder not consumed")
+		}
+	}
+}
