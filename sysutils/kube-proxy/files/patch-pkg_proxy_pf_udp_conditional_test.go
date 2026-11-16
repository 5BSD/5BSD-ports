--- pkg/proxy/pf/udp_conditional_test.go.orig
+++ pkg/proxy/pf/udp_conditional_test.go
@@ -0,0 +1,238 @@
+package pf
+
+import (
+	"context"
+	"errors"
+	"net/netip"
+	"reflect"
+	"strings"
+	"testing"
+)
+
+func conditionalFixture() udpConditionalBatch {
+	key := udpConditionalKey{Addresses: [2]netip.Addr{netip.MustParseAddr("192.0.2.1"), netip.MustParseAddr("198.51.100.2")}, Ports: [2]uint16{0x1234, 0xabcd}, RDomain: 0x1234}
+	return udpConditionalBatch{Anchor: "cni-rdr/kube-svc-TEST", RetiredOwner: "k8s-udp-" + strings.Repeat("a", 32), Generation: "k8s-udp-" + strings.Repeat("b", 32), Mode: udpConditionalDelete, States: []udpConditionalState{{ID: 0x0102030405060708, Creator: 0xa1b2c3d4, Interface: "vtnet0", Keys: [2]udpConditionalKey{key, key}}}}
+}
+func TestUDPConditionalNetworkEncoding(t *testing.T) {
+	b := conditionalFixture()
+	b.States[0].Out = true
+	b.Mode = udpConditionalDryRun
+	q, err := encodeUDPConditional(b)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if q[0].ID != [8]byte{1, 2, 3, 4, 5, 6, 7, 8} || q[0].Creator != [4]byte{0xa1, 0xb2, 0xc3, 0xd4} || q[0].Keys[0].Addresses[0] != [4]byte{192, 0, 2, 1} || q[0].Keys[1].Ports[1] != [2]byte{0xab, 0xcd} || q[0].Keys[0].RDomain != 0x1234 || !q[0].Out || !q[0].DryRun {
+		t.Fatalf("bad encoding: %+v", q[0])
+	}
+	for _, bytes := range [][]byte{q[0].Interface[len(b.States[0].Interface):], q[0].Anchor[len(b.Anchor):], q[0].Owner[len(b.RetiredOwner):], q[0].Generation[len(b.Generation):]} {
+		for _, v := range bytes {
+			if v != 0 {
+				t.Fatal("noncanonical string tail")
+			}
+		}
+	}
+}
+func TestUDPConditionalRejectsBeforeOpen(t *testing.T) {
+	cases := map[string]func(*udpConditionalBatch){
+		"mode":                func(b *udpConditionalBatch) { b.Mode = udpConditionalInvalid },
+		"empty":               func(b *udpConditionalBatch) { b.States = nil },
+		"over-bound":          func(b *udpConditionalBatch) { b.States = make([]udpConditionalState, 65) },
+		"root":                func(b *udpConditionalBatch) { b.Anchor = "" },
+		"foreign":             func(b *udpConditionalBatch) { b.Anchor = "cni-rdr/other" },
+		"wildcard":            func(b *udpConditionalBatch) { b.Anchor += "*" },
+		"nested":              func(b *udpConditionalBatch) { b.Anchor += "/child" },
+		"nul":                 func(b *udpConditionalBatch) { b.Anchor += "\x00" },
+		"anchor-length":       func(b *udpConditionalBatch) { b.Anchor += strings.Repeat("a", 1024) },
+		"same-generation":     func(b *udpConditionalBatch) { b.Generation = b.RetiredOwner },
+		"empty-generation":    func(b *udpConditionalBatch) { b.Generation = "" },
+		"empty-owner":         func(b *udpConditionalBatch) { b.RetiredOwner = "" },
+		"no-rules-generation": func(b *udpConditionalBatch) { b.NoRules = true },
+		"zero-id":             func(b *udpConditionalBatch) { b.States[0].ID = 0 },
+		"zero-creator":        func(b *udpConditionalBatch) { b.States[0].Creator = 0 },
+		"interface-overflow":  func(b *udpConditionalBatch) { b.States[0].Interface = strings.Repeat("a", 16) },
+		"interface-nul":       func(b *udpConditionalBatch) { b.States[0].Interface = "lo\x000" },
+		"duplicate":           func(b *udpConditionalBatch) { b.States = append(b.States, b.States[0]) },
+		"ipv6":                func(b *udpConditionalBatch) { b.States[0].Keys[0].Addresses[0] = netip.MustParseAddr("::1") },
+		"mapped-ipv6": func(b *udpConditionalBatch) {
+			b.States[0].Keys[0].Addresses[0] = netip.MustParseAddr("::ffff:192.0.2.1")
+		},
+		"port-zero":    func(b *udpConditionalBatch) { b.States[0].Keys[1].Ports[1] = 0 },
+		"cross-domain": func(b *udpConditionalBatch) { b.States[0].Keys[1].RDomain++ },
+	}
+	for name, change := range cases {
+		t.Run(name, func(t *testing.T) {
+			b := conditionalFixture()
+			change(&b)
+			opened := false
+			_, err := runUDPConditional(context.Background(), b, func() (udpConditionalSession, error) { opened = true; return nil, errors.New("should not open") })
+			if err == nil || opened {
+				t.Fatalf("invalid request reached PF: %v opened=%v", err, opened)
+			}
+		})
+	}
+}
+
+type conditionalFake struct {
+	events                                 []string
+	acquireErr, applyErr, endErr, closeErr error
+	ticket                                 uint32
+	outcomes                               []udpConditionalOutcome
+	calls                                  int
+	afterApply                             func()
+}
+
+func (f *conditionalFake) acquire(string) (uint32, error) {
+	f.events = append(f.events, "getrules")
+	return f.ticket, f.acquireErr
+}
+func (f *conditionalFake) conditional(q udpConditionalWire, ticket uint32) (udpConditionalOutcome, error) {
+	f.events = append(f.events, "conditional")
+	f.calls++
+	if ticket != f.ticket {
+		panic("cross-session ticket")
+	}
+	if q.NoRules && ticket != 0 {
+		panic("NO_RULES ticket")
+	}
+	if f.afterApply != nil {
+		f.afterApply()
+	}
+	if f.applyErr != nil {
+		return udpConditionalUnknown, f.applyErr
+	}
+	return f.outcomes[f.calls-1], nil
+}
+func (f *conditionalFake) end(ticket uint32) error {
+	f.events = append(f.events, "end")
+	if ticket != f.ticket {
+		panic("wrong release ticket")
+	}
+	return f.endErr
+}
+func (f *conditionalFake) close() error { f.events = append(f.events, "close"); return f.closeErr }
+func fakeOpen(f *conditionalFake) func() (udpConditionalSession, error) {
+	return func() (udpConditionalSession, error) { f.events = append(f.events, "open"); return f, nil }
+}
+func TestUDPConditionalLifecycle(t *testing.T) {
+	sentinel := errors.New("injected")
+	cases := []struct {
+		name                       string
+		acquire, apply, end, close error
+		want                       []string
+	}{
+		{"success", nil, nil, nil, nil, []string{"open", "getrules", "conditional", "end", "close"}},
+		{"acquire-error", sentinel, nil, nil, nil, []string{"open", "getrules", "close"}},
+		{"conditional-error", nil, sentinel, nil, nil, []string{"open", "getrules", "conditional", "end", "close"}},
+		{"end-error", nil, nil, sentinel, nil, []string{"open", "getrules", "conditional", "end", "close"}},
+		{"close-error", nil, nil, nil, sentinel, []string{"open", "getrules", "conditional", "end", "close"}},
+		{"all-cleanup-errors", nil, sentinel, sentinel, sentinel, []string{"open", "getrules", "conditional", "end", "close"}},
+	}
+	for _, tc := range cases {
+		t.Run(tc.name, func(t *testing.T) {
+			f := &conditionalFake{ticket: 0, outcomes: []udpConditionalOutcome{udpConditionalDeleted}, acquireErr: tc.acquire, applyErr: tc.apply, endErr: tc.end, closeErr: tc.close}
+			out, err := runUDPConditional(context.Background(), conditionalFixture(), fakeOpen(f))
+			if !reflect.DeepEqual(f.events, tc.want) {
+				t.Fatalf("events %v", f.events)
+			}
+			if tc.name == "success" {
+				if err != nil || out[0] != udpConditionalDeleted {
+					t.Fatal(out, err)
+				}
+			} else if !errors.Is(err, sentinel) {
+				t.Fatalf("lost operation/cleanup error: %v", err)
+			}
+			if tc.apply != nil && out[0] != udpConditionalUnknown {
+				t.Fatal("failed call not unknown")
+			}
+			if tc.end != nil && tc.apply == nil && out[0] != udpConditionalDeleted {
+				t.Fatal("cleanup lost completed deletion")
+			}
+		})
+	}
+}
+func TestUDPConditionalNoRulesExplicit(t *testing.T) {
+	b := conditionalFixture()
+	b.NoRules = true
+	b.Generation = ""
+	f := &conditionalFake{outcomes: []udpConditionalOutcome{udpConditionalDeleted}}
+	out, err := runUDPConditional(context.Background(), b, fakeOpen(f))
+	if err != nil || out[0] != udpConditionalDeleted || !reflect.DeepEqual(f.events, []string{"open", "conditional", "close"}) {
+		t.Fatal(out, err, f.events)
+	}
+}
+func TestUDPConditionalOutcomes(t *testing.T) {
+	for _, value := range []udpConditionalOutcome{udpConditionalDeleted, udpConditionalAbsent, udpConditionalMismatch, udpConditionalStale, udpConditionalMatch, udpConditionalUnknown, 99} {
+		for _, mode := range []udpConditionalMode{udpConditionalDryRun, udpConditionalDelete} {
+			b := conditionalFixture()
+			b.Mode = mode
+			f := &conditionalFake{ticket: 42, outcomes: []udpConditionalOutcome{value}}
+			out, err := runUDPConditional(context.Background(), b, fakeOpen(f))
+			valid := value >= udpConditionalDeleted && value <= udpConditionalMatch && !(mode == udpConditionalDryRun && value == udpConditionalDeleted) && !(mode == udpConditionalDelete && value == udpConditionalMatch)
+			if valid {
+				if out[0] != value {
+					t.Fatal(value, out)
+				}
+				if (err != nil) != (value == udpConditionalStale) {
+					t.Fatal(value, err)
+				}
+			} else if err == nil || out[0] != udpConditionalUnknown {
+				t.Fatal("invalid outcome accepted", value, out, err)
+			}
+		}
+	}
+}
+func TestUDPConditionalBoundAndCancellation(t *testing.T) {
+	b := conditionalFixture()
+	template := b.States[0]
+	b.States = make([]udpConditionalState, 64)
+	for i := range b.States {
+		b.States[i] = template
+		b.States[i].ID = uint64(i + 1)
+	}
+	f := &conditionalFake{ticket: 7, outcomes: make([]udpConditionalOutcome, 64)}
+	for i := range f.outcomes {
+		f.outcomes[i] = udpConditionalAbsent
+	}
+	out, err := runUDPConditional(context.Background(), b, fakeOpen(f))
+	if err != nil || len(out) != 64 || f.calls != 64 {
+		t.Fatal(out, err, f.calls)
+	}
+	ctx, cancel := context.WithCancel(context.Background())
+	f = &conditionalFake{ticket: 7, outcomes: []udpConditionalOutcome{udpConditionalDeleted}, afterApply: cancel}
+	out, err = runUDPConditional(ctx, b, fakeOpen(f))
+	if !errors.Is(err, context.Canceled) || f.calls != 1 || out[0] != udpConditionalDeleted || out[1] != udpConditionalUnknown || f.events[len(f.events)-2] != "end" {
+		t.Fatal(out, err, f.events)
+	}
+	f = &conditionalFake{}
+	_, err = runUDPConditional(ctx, b, fakeOpen(f))
+	if !errors.Is(err, context.Canceled) || len(f.events) != 0 {
+		t.Fatal(err, f.events)
+	}
+}
+func TestUDPConditionalStaleStopsBatch(t *testing.T) {
+	b := conditionalFixture()
+	b.States = append(b.States, b.States[0])
+	b.States[1].ID++
+	f := &conditionalFake{ticket: 3, outcomes: []udpConditionalOutcome{udpConditionalStale}}
+	out, err := runUDPConditional(context.Background(), b, fakeOpen(f))
+	if !errors.Is(err, errUDPConditionalStale) || f.calls != 1 || out[0] != udpConditionalStale || out[1] != udpConditionalUnknown {
+		t.Fatal(out, err, f.events)
+	}
+}
+func TestUDPConditionalUnsupportedNoFallback(t *testing.T) {
+	f := &conditionalFake{ticket: 2, applyErr: errUDPConditionalUnsupported}
+	out, err := runUDPConditional(context.Background(), conditionalFixture(), fakeOpen(f))
+	if !errors.Is(err, errUDPConditionalUnsupported) || f.calls != 1 || out[0] != udpConditionalUnknown || !reflect.DeepEqual(f.events, []string{"open", "getrules", "conditional", "end", "close"}) {
+		t.Fatal(out, err, f.events)
+	}
+}
+
+// Zero addresses are exact values in K1, not wildcard predicates.
+func TestUDPConditionalZeroAddressIsExact(t *testing.T) {
+	b := conditionalFixture()
+	b.States[0].Keys[0].Addresses[0] = netip.MustParseAddr("0.0.0.0")
+	q, err := encodeUDPConditional(b)
+	if err != nil || q[0].Keys[0].Addresses[0] != [4]byte{} {
+		t.Fatal(q, err)
+	}
+}
