--- pkg/proxy/pf/udp_inventory_freebsd_test.go.orig
+++ pkg/proxy/pf/udp_inventory_freebsd_test.go
@@ -0,0 +1,146 @@
+//go:build freebsd && cgo
+
+package pf
+
+import (
+	"context"
+	"encoding/binary"
+	"errors"
+	"fmt"
+	"reflect"
+	"syscall"
+	"testing"
+	"unsafe"
+)
+
+// Real native struct and C field-copy helper; no PF open/ioctl. Header layout
+// assertions guard every fixture offset; compiler include evidence is separate.
+func TestUDPInventoryNativeLayoutDecode(t *testing.T) {
+	native := newNativeUDPInventoryRecord()
+	raw := unsafe.Slice((*byte)(unsafe.Pointer(&native)), int(unsafe.Sizeof(native)))
+	if len(raw) != 264 {
+		t.Fatal("unexpected native state size")
+	}
+	want := inventoryFixture()
+	copy(raw[:8], want.ID[:])
+	copy(raw[8:24], want.Interface[:])
+	copy(raw[236:240], want.Creator[:])
+	raw[251] = want.Protocol
+	raw[252] = want.Direction
+	for i, offset := range []int{24, 64} {
+		for j := 0; j < 2; j++ {
+			copy(raw[offset+j*16:offset+(j+1)*16], want.Address[i][j][:])
+			copy(raw[offset+32+j*2:offset+34+j*2], want.Port[i][j][:])
+		}
+		copy(raw[offset+36:offset+38], want.RDomain[i][:])
+		raw[offset+38] = 2
+	}
+	got := decodeNativeUDPInventoryRecord(&native)
+	if !reflect.DeepEqual(got, want) {
+		t.Fatalf("packed/native copy mismatch: %+v != %+v", got, want)
+	}
+	decoded, err := decodeUDPInventory(got)
+	if err != nil || decoded.ID != binary.BigEndian.Uint64(want.ID[:]) {
+		t.Fatal("native-to-planner decode", err)
+	}
+	raw[24+38] = 28
+	got = decodeNativeUDPInventoryRecord(&native)
+	if got.Family[0] != 6 || got.Family[1] != 4 {
+		t.Fatal("native family translation")
+	}
+	raw[24+38] = 255
+	got = decodeNativeUDPInventoryRecord(&native)
+	if _, err = decodeUDPInventory(got); err == nil {
+		t.Fatal("unknown native family accepted")
+	}
+}
+
+type inventoryCancelAtCheck struct {
+	context.Context
+	checks, at int
+}
+
+func (c *inventoryCancelAtCheck) Err() error {
+	c.checks++
+	if c.checks >= c.at {
+		return context.Canceled
+	}
+	return nil
+}
+
+func TestUDPInventoryNativeBatchBoundariesAndCancellation(t *testing.T) {
+	for _, count := range []int{0, 1, 255, 256, 257, 100001} {
+		t.Run(fmt.Sprint(count), func(t *testing.T) {
+			records := newNativeUDPInventoryRecords(count)
+			for i := range records {
+				raw := unsafe.Slice((*byte)(unsafe.Pointer(&records[i])), int(unsafe.Sizeof(records[i])))
+				binary.BigEndian.PutUint64(raw[:8], uint64(i+1))
+				binary.BigEndian.PutUint32(raw[236:240], 0xa1b2c3d4)
+				copy(raw[8:24], "vtnet0")
+				raw[251] = 17
+				if count > 100000 && i < count-1 {
+					raw[251] = 6
+				}
+				raw[252] = 1
+				for _, offset := range []int{24, 64} {
+					raw[offset+38] = 2
+					binary.BigEndian.PutUint32(raw[offset:offset+4], 0x0af40104)
+					binary.BigEndian.PutUint32(raw[offset+16:offset+20], 0x0af50000+uint32(i+1))
+					binary.BigEndian.PutUint16(raw[offset+32:offset+34], 41000)
+					binary.BigEndian.PutUint16(raw[offset+34:offset+36], uint16(8000+i))
+				}
+			}
+			rows, err := decodeNativeUDPInventoryRecords(context.Background(), records)
+			if err != nil || len(rows) != count {
+				t.Fatalf("batch count%d: %d %v", count, len(rows), err)
+			}
+			for i, r := range rows {
+				state, err := decodeUDPInventory(r)
+				if err != nil {
+					t.Fatal(err)
+				}
+				if state.Protocol != func() uint8 {
+					if count > 100000 && i < count-1 {
+						return 6
+					}
+					return 17
+				}() || state.ID != uint64(i+1) || binary.BigEndian.Uint32(r.Address[1][1][:4]) != 0x0af50000+uint32(i+1) || state.Stack.Address[1].Port() != uint16(8000+i) {
+					t.Fatalf("batch skipped/repeated/corrupted row%d: %+v", i, state)
+				}
+			}
+			if count == 257 {
+				// Initial check, beforechunk1, afterchunk1, then BEFOREchunk2 cancels.
+				ctx := &inventoryCancelAtCheck{Context: context.Background(), at: 4}
+				rows, err = decodeNativeUDPInventoryRecords(ctx, records)
+				if !errors.Is(err, context.Canceled) || rows != nil || ctx.checks != 4 {
+					t.Fatalf("no cancellation between chunks: %d %v", ctx.checks, err)
+				}
+			}
+		})
+	}
+}
+func TestUDPInventoryNativeCreatorEndian(t *testing.T) {
+	if got := nativeUDPInventoryStatusFixture([4]byte{0xa1, 0xb2, 0xc3, 0xd4}); got != 0xa1b2c3d4 {
+		t.Fatalf("creator endian: %08x", got)
+	}
+}
+
+func TestUDPInventoryNativeSizeAndAllocationErrors(t *testing.T) {
+	for _, n := range []uint64{0, 264, 264 * 100000} {
+		got, err := nativeUDPInventoryCountFixture(n)
+		if err != nil || got != n/264 {
+			t.Fatal(n, got, err)
+		}
+	}
+	for _, n := range []uint64{1, 265, ^uint64(0)} {
+		if _, err := nativeUDPInventoryCountFixture(n); err == nil {
+			t.Fatal("invalid byte length", n)
+		}
+	}
+	if err := nativeUDPInventoryAllocationFixture(100000); !errors.Is(err, syscall.ENOMEM) {
+		t.Fatal(err)
+	}
+	if err := nativeUDPInventoryAllocationFixture(^uint64(0)); !errors.Is(err, syscall.EOVERFLOW) {
+		t.Fatal(err)
+	}
+}
