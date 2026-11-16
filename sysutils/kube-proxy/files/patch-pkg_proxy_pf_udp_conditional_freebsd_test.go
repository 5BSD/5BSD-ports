--- pkg/proxy/pf/udp_conditional_freebsd_test.go.orig
+++ pkg/proxy/pf/udp_conditional_freebsd_test.go
@@ -0,0 +1,57 @@
+//go:build freebsd && cgo
+
+package pf
+
+import (
+	"bytes"
+	"encoding/binary"
+	"testing"
+	"unsafe"
+)
+
+// Pure native structure conversion only: no /dev/pf open or ioctl.
+func TestUDPConditionalNativeLayout(t *testing.T) {
+	b := conditionalFixture()
+	b.States[0].Out = true
+	b.Mode = udpConditionalDryRun
+	q, err := encodeUDPConditional(b)
+	if err != nil {
+		t.Fatal(err)
+	}
+	n := encodeNativeUDPConditional(q[0], 0x12345678)
+	raw := unsafe.Slice((*byte)(unsafe.Pointer(&n)), int(unsafe.Sizeof(n)))
+	if len(raw) != 1248 || !bytes.Equal(raw[:8], []byte{1, 2, 3, 4, 5, 6, 7, 8}) || !bytes.Equal(raw[8:12], []byte{0xa1, 0xb2, 0xc3, 0xd4}) {
+		t.Fatal("ID/creator/size ABI")
+	}
+	if binary.NativeEndian.Uint32(raw[12:16]) != 1 || binary.NativeEndian.Uint32(raw[24:28]) != 0x12345678 || raw[28] != 17 || raw[29] != 2 || raw[30] != 0 || raw[31] != 0 {
+		t.Fatal("scalar ABI")
+	}
+	if binary.NativeEndian.Uint32(raw[16:20]) != 1 || binary.NativeEndian.Uint32(raw[20:24]) != 0 {
+		t.Fatal("dryrun/result ABI")
+	}
+	for _, offset := range []int{32, 48} {
+		if !bytes.Equal(raw[offset:offset+8], []byte{192, 0, 2, 1, 198, 51, 100, 2}) || !bytes.Equal(raw[offset+8:offset+12], []byte{0x12, 0x34, 0xab, 0xcd}) || binary.NativeEndian.Uint16(raw[offset+12:offset+14]) != 0x1234 || raw[offset+14] != 2 || raw[offset+15] != 0 {
+			t.Fatal("key conversion/endian")
+		}
+	}
+	for offset, s := range map[int]string{64: "vtnet0", 80: b.Anchor, 1104: b.RetiredOwner, 1168: b.Generation} {
+		if string(raw[offset:offset+len(s)]) != s || raw[offset+len(s)] != 0 {
+			t.Fatal("string offset")
+		}
+	}
+	if !bytes.Equal(raw[1232:], make([]byte, 16)) {
+		t.Fatal("reserved tail")
+	}
+	b.NoRules = true
+	b.Generation = ""
+	b.Mode = udpConditionalDelete
+	q, err = encodeUDPConditional(b)
+	if err != nil {
+		t.Fatal(err)
+	}
+	n = encodeNativeUDPConditional(q[0], 0)
+	raw = unsafe.Slice((*byte)(unsafe.Pointer(&n)), int(unsafe.Sizeof(n)))
+	if binary.NativeEndian.Uint32(raw[16:20]) != 2 || binary.NativeEndian.Uint32(raw[24:28]) != 0 || !bytes.Equal(raw[1168:1232], make([]byte, 64)) {
+		t.Fatal("NO_RULES ABI")
+	}
+}
