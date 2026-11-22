--- pkg/proxy/pf/udp_inventory_test.go.orig
+++ pkg/proxy/pf/udp_inventory_test.go
@@ -0,0 +1,332 @@
+package pf
+
+import (
+	"context"
+	"encoding/binary"
+	"errors"
+	"net/netip"
+	"reflect"
+	"syscall"
+	"testing"
+)
+
+func inventoryFixture() udpInventoryRaw {
+	var r udpInventoryRaw
+	binary.BigEndian.PutUint64(r.ID[:], 0x0102030405060708)
+	binary.BigEndian.PutUint32(r.Creator[:], 0xa1b2c3d4)
+	copy(r.Interface[:], "vtnet0")
+	r.Protocol = 17
+	r.Direction = 1
+	r.Family = [2]uint8{4, 4}
+	for i := range r.Address {
+		copy(r.Address[i][0][:], []byte{10, 244, 1, 4})
+		copy(r.Address[i][1][:], []byte{10, 96, 0, 20})
+		binary.BigEndian.PutUint16(r.Port[i][0][:], 41000)
+		binary.BigEndian.PutUint16(r.Port[i][1][:], 5353)
+		binary.BigEndian.PutUint16(r.RDomain[i][:], 0x1234)
+	}
+	copy(r.Address[1][1][:], []byte{10, 244, 1, 8})
+	binary.BigEndian.PutUint16(r.Port[1][1][:], 8080)
+	return r
+}
+
+type inventoryFake struct {
+	sizeFn       func(context.Context) (int, error)
+	creatorCalls int
+	creatorFn    func(context.Context) (uint32, error)
+	capacities   []int
+	reads        func(context.Context, int) (udpInventoryRead, error)
+	closes       int
+	closeFn      func() error
+}
+
+func (f *inventoryFake) creator(ctx context.Context) (uint32, error) {
+	f.creatorCalls++
+	if f.creatorFn != nil {
+		return f.creatorFn(ctx)
+	}
+	if err := ctx.Err(); err != nil {
+		return 0, err
+	}
+	return 0xa1b2c3d4, nil
+}
+func (f *inventoryFake) read(ctx context.Context, n int) (udpInventoryRead, error) {
+	f.capacities = append(f.capacities, n)
+	return f.reads(ctx, n)
+}
+func (f *inventoryFake) close() error {
+	f.closes++
+	if f.closeFn != nil {
+		return f.closeFn()
+	}
+	return nil
+}
+func (f *inventoryFake) open() (udpInventorySession, error) { return f, nil }
+
+func TestUDPInventoryDecodeFieldsAndFamilies(t *testing.T) {
+	r := inventoryFixture()
+	s, err := decodeUDPInventory(r)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if s.ID != 0x0102030405060708 || s.Creator != 0xa1b2c3d4 || s.Interface != "vtnet0" || s.Protocol != 17 || s.Direction != 1 || s.Wire.RoutingDomain != 0x1234 {
+		t.Fatalf("scalar/endian: %+v", s)
+	}
+	if s.Wire.Address[1] != netip.MustParseAddrPort("10.96.0.20:5353") || s.Stack.Address[1] != netip.MustParseAddrPort("10.244.1.8:8080") || s.Stack.Address[0] != netip.MustParseAddrPort("10.244.1.4:41000") {
+		t.Fatalf("wire/stack order: %+v", s)
+	}
+	r.Family = [2]uint8{6, 6}
+	v6 := netip.MustParseAddr("2001:db8::1").As16()
+	for i := range r.Address {
+		for j := range r.Address[i] {
+			r.Address[i][j] = v6
+		}
+	}
+	s, err = decodeUDPInventory(r)
+	if err != nil || s.Wire.Address[0].Addr() != netip.AddrFrom16(v6) {
+		t.Fatal("IPv6 lost or unmapped", err)
+	}
+	r.Family[0] = 0
+	if _, err = decodeUDPInventory(r); err == nil {
+		t.Fatal("unknown family accepted")
+	}
+	r = inventoryFixture()
+	for i := range r.Interface {
+		r.Interface[i] = 'x'
+	}
+	if _, err = decodeUDPInventory(r); err == nil {
+		t.Fatal("unterminated interface accepted")
+	}
+	// TCP/zero ports are legitimate inventory data, filtered by the selector.
+	r = inventoryFixture()
+	r.Protocol = 6
+	r.Port[0][0] = [2]byte{}
+	if _, err = decodeUDPInventory(r); err != nil {
+		t.Fatal(err)
+	}
+}
+func TestUDPInventoryRejectsBeforeOpen(t *testing.T) {
+	opened := 0
+	open := func() (udpInventorySession, error) { opened++; return nil, errors.New("unexpected open") }
+	for _, bounds := range [][2]int{{0, 1}, {2, 1}, {1, udpInventoryMaximum + 1}, {-1, 4}} {
+		out, err := runUDPInventory(context.Background(), bounds[0], bounds[1], open)
+		if err == nil || out.Complete {
+			t.Fatal("bad bounds accepted")
+		}
+	}
+	if _, err := runUDPInventory(nil, 1, 2, open); err == nil {
+		t.Fatal("nil context")
+	}
+	ctx, cancel := context.WithCancel(context.Background())
+	cancel()
+	if _, err := runUDPInventory(ctx, 1, 2, open); !errors.Is(err, context.Canceled) {
+		t.Fatal(err)
+	}
+	if opened != 0 {
+		t.Fatal("opened before validation/cancellation")
+	}
+}
+func TestUDPInventoryBoundedGrowthAndEmpty(t *testing.T) {
+	f := &inventoryFake{reads: func(_ context.Context, n int) (udpInventoryRead, error) {
+		if n < 8 {
+			return udpInventoryRead{Count: n}, nil
+		}
+		return udpInventoryRead{Count: 1, Rows: []udpInventoryRaw{inventoryFixture()}}, nil
+	}}
+	out, err := runUDPInventory(context.Background(), 2, 8, f.open)
+	if err != nil || !out.Complete || out.LocalCreator != 0xa1b2c3d4 || len(out.States) != 1 || f.closes != 1 || !reflect.DeepEqual(f.capacities, []int{2, 4, 8}) {
+		t.Fatalf("growth: %+v %v %+v", out, err, f)
+	}
+	f = &inventoryFake{reads: func(_ context.Context, n int) (udpInventoryRead, error) { return udpInventoryRead{Count: n}, nil }}
+	out, err = runUDPInventory(context.Background(), udpInventoryInitial, udpInventoryMaximum, f.open)
+	if err == nil || out.Complete || len(out.States) != 0 || len(f.capacities) == 0 || f.capacities[len(f.capacities)-1] != udpInventoryMaximum || f.closes != 1 {
+		t.Fatalf("full maximum wasn't incomplete: %+v %v %+v", out, err, f)
+	}
+	f = &inventoryFake{reads: func(context.Context, int) (udpInventoryRead, error) { return udpInventoryRead{}, nil }}
+	out, err = runUDPInventory(context.Background(), 1, 1, f.open)
+	if err != nil || !out.Complete || len(out.States) != 0 {
+		t.Fatalf("empty inventory: %+v %v", out, err)
+	}
+}
+func TestUDPInventoryFailuresAndCloseDiscardSnapshot(t *testing.T) {
+	sentinel := errors.New("fixture failure")
+	for _, name := range []string{"read", "close", "count-large", "count-negative", "row-mismatch", "decode"} {
+		t.Run(name, func(t *testing.T) {
+			f := &inventoryFake{reads: func(context.Context, int) (udpInventoryRead, error) {
+				return udpInventoryRead{Count: 1, Rows: []udpInventoryRaw{inventoryFixture()}}, nil
+			}}
+			switch name {
+			case "read":
+				f.reads = func(context.Context, int) (udpInventoryRead, error) { return udpInventoryRead{}, sentinel }
+			case "close":
+				f.closeFn = func() error { return sentinel }
+			case "count-large":
+				f.reads = func(context.Context, int) (udpInventoryRead, error) { return udpInventoryRead{Count: 3}, nil }
+			case "count-negative":
+				f.reads = func(context.Context, int) (udpInventoryRead, error) { return udpInventoryRead{Count: -1}, nil }
+			case "row-mismatch":
+				f.reads = func(context.Context, int) (udpInventoryRead, error) { return udpInventoryRead{Count: 1}, nil }
+			case "decode":
+				f.reads = func(context.Context, int) (udpInventoryRead, error) {
+					return udpInventoryRead{Count: 1, Rows: []udpInventoryRaw{{}}}, nil
+				}
+			}
+			out, err := runUDPInventory(context.Background(), 2, 2, f.open)
+			if err == nil || out.Complete || len(out.States) != 0 || f.closes != 1 {
+				t.Fatalf("failure exposed snapshot %+v %v", out, err)
+			}
+		})
+	}
+}
+func TestUDPInventoryCancellationAroundCalls(t *testing.T) {
+	for _, point := range []string{"open", "read", "close"} {
+		t.Run(point, func(t *testing.T) {
+			ctx, cancel := context.WithCancel(context.Background())
+			defer cancel()
+			f := &inventoryFake{reads: func(context.Context, int) (udpInventoryRead, error) {
+				if point == "read" {
+					cancel()
+				}
+				return udpInventoryRead{Count: 1, Rows: []udpInventoryRaw{inventoryFixture()}}, nil
+			}, closeFn: func() error {
+				if point == "close" {
+					cancel()
+				}
+				return nil
+			}}
+			open := func() (udpInventorySession, error) {
+				if point == "open" {
+					cancel()
+				}
+				return f, nil
+			}
+			out, err := runUDPInventory(ctx, 2, 2, open)
+			if !errors.Is(err, context.Canceled) || out.Complete || len(out.States) != 0 || f.closes != 1 {
+				t.Fatalf("cancellation leaked result: %+v %v", out, err)
+			}
+			if point == "open" && len(f.capacities) != 0 {
+				t.Fatal("read after cancellation")
+			}
+		})
+	}
+}
+
+func TestUDPInventoryNilAndFailedOpen(t *testing.T) {
+	for _, errOpen := range []error{nil, errors.New("open failed")} {
+		out, err := runUDPInventory(context.Background(), 1, 1, func() (udpInventorySession, error) { return nil, errOpen })
+		if err == nil || out.Complete || len(out.States) != 0 {
+			t.Fatalf("invalid opener succeeded: %+v %v", out, err)
+		}
+	}
+}
+
+func TestUDPInventoryLocalCreatorStability(t *testing.T) {
+	for _, name := range []string{"zero", "changed", "status-error", "cancel"} {
+		t.Run(name, func(t *testing.T) {
+			ctx, cancel := context.WithCancel(context.Background())
+			defer cancel()
+			calls := 0
+			f := &inventoryFake{reads: func(context.Context, int) (udpInventoryRead, error) { return udpInventoryRead{}, nil }, creatorFn: func(context.Context) (uint32, error) {
+				calls++
+				if name == "zero" {
+					return 0, nil
+				}
+				if calls == 2 {
+					switch name {
+					case "changed":
+						return 9, nil
+					case "status-error":
+						return 0, errors.New("status")
+					case "cancel":
+						cancel()
+					}
+				}
+				return 1, nil
+			}}
+			out, err := runUDPInventory(ctx, 1, 1, f.open)
+			if err == nil || out.Complete || out.LocalCreator != 0 || f.closes != 1 {
+				t.Fatalf("unstable creator published: %+v %v", out, err)
+			}
+		})
+	}
+}
+
+func (f *inventoryFake) size(ctx context.Context) (int, error) {
+	if f.sizeFn != nil {
+		return f.sizeFn(ctx)
+	}
+	return 0, ctx.Err()
+}
+
+func TestUDPInventoryDynamicSizingAndResourceErrors(t *testing.T) {
+	t.Run("tcp-heavy", func(t *testing.T) {
+		rows := make([]udpInventoryRaw, 100001)
+		for i := range rows {
+			rows[i] = inventoryFixture()
+			rows[i].Protocol = 6
+		}
+		rows[100000].Protocol = 17
+		f := &inventoryFake{sizeFn: func(context.Context) (int, error) { return len(rows), nil }, reads: func(_ context.Context, n int) (udpInventoryRead, error) {
+			if n <= len(rows) {
+				t.Fatal("no headroom", n)
+			}
+			return udpInventoryRead{Rows: rows, Count: len(rows)}, nil
+		}}
+		got, err := runUDPInventory(context.Background(), udpInventoryInitial, udpInventoryMaximum, f.open)
+		if err != nil || !got.Complete || len(got.States) != len(rows) || got.States[100000].Protocol != 17 {
+			t.Fatal("TCP-heavy omission", err)
+		}
+	})
+	t.Run("growth-after-query", func(t *testing.T) {
+		queries := 0
+		f := &inventoryFake{sizeFn: func(context.Context) (int, error) {
+			queries++
+			if queries == 1 {
+				return 2, nil
+			}
+			return 9, nil
+		}, reads: func(_ context.Context, n int) (udpInventoryRead, error) {
+			if n == 4 {
+				return udpInventoryRead{Count: n}, nil
+			}
+			return udpInventoryRead{}, nil
+		}}
+		got, err := runUDPInventory(context.Background(), 1, 100, f.open)
+		if err != nil || !got.Complete || !reflect.DeepEqual(f.capacities, []int{4, 18}) {
+			t.Fatal(err, f.capacities)
+		}
+	})
+	for _, n := range []int{-1, udpInventoryMaximum + 1} {
+		f := &inventoryFake{sizeFn: func(context.Context) (int, error) { return n, nil }}
+		got, err := runUDPInventory(context.Background(), 1, udpInventoryMaximum, f.open)
+		if err == nil || got.Complete || len(f.capacities) != 0 {
+			t.Fatal("bad query", n)
+		}
+	}
+	t.Run("enomem-retry", func(t *testing.T) {
+		failed := true
+		f := &inventoryFake{reads: func(context.Context, int) (udpInventoryRead, error) {
+			if failed {
+				return udpInventoryRead{}, syscall.ENOMEM
+			}
+			return udpInventoryRead{}, nil
+		}}
+		got, err := runUDPInventory(context.Background(), 1, 100, f.open)
+		if !errors.Is(err, syscall.ENOMEM) || got.Complete {
+			t.Fatal(err)
+		}
+		failed = false
+		got, err = runUDPInventory(context.Background(), 1, 100, f.open)
+		if err != nil || !got.Complete {
+			t.Fatal(err)
+		}
+	})
+	t.Run("query-cancel", func(t *testing.T) {
+		ctx, cancel := context.WithCancel(context.Background())
+		f := &inventoryFake{sizeFn: func(context.Context) (int, error) { cancel(); return 100000, nil }}
+		got, err := runUDPInventory(ctx, 1, udpInventoryMaximum, f.open)
+		if !errors.Is(err, context.Canceled) || got.Complete || len(f.capacities) != 0 {
+			t.Fatal(err)
+		}
+	})
+}
