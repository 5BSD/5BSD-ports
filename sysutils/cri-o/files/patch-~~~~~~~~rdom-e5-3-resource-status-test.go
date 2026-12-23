--- /dev/null
+++ internal/oci/resource_rdom_readback_freebsd_test.go
@@ -0,0 +1,18 @@
+package oci
+
+import "testing"
+
+func TestParseRDOMResources(t *testing.T) {
+	got, err := parseRDOMResources([]byte(`{"cpu":{"quota_us":25000,"period_us":100000},"memory":{"limit":67108864,"committed":4194304}}`))
+	if err != nil { t.Fatal(err) }
+	if got.CPU.QuotaUS == nil || *got.CPU.QuotaUS != 25000 || got.CPU.PeriodUS == nil || *got.CPU.PeriodUS != 100000 { t.Fatalf("cpu: %+v", got.CPU) }
+	if got.Memory.LimitBytes == nil || *got.Memory.LimitBytes != 67108864 || got.Memory.CommittedBytes == nil || *got.Memory.CommittedBytes != 4194304 { t.Fatalf("memory: %+v", got.Memory) }
+}
+
+func TestParseRDOMResourcesUnlimitedAndMalformed(t *testing.T) {
+	got, err := parseRDOMResources([]byte(`{"cpu":{"quota_us":-1,"period_us":100000},"memory":{"limit":-1}}`))
+	if err != nil || got.CPU.QuotaUS == nil || *got.CPU.QuotaUS != -1 || got.Memory.LimitBytes == nil || *got.Memory.LimitBytes != -1 { t.Fatalf("readback=%+v err=%v", got, err) }
+	for _, data := range [][]byte{[]byte(`{`), []byte(`{} {}`)} {
+		if _, err := parseRDOMResources(data); err == nil { t.Fatalf("accepted malformed readback %q", data) }
+	}
+}
