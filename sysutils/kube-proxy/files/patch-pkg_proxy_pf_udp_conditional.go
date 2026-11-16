--- pkg/proxy/pf/udp_conditional.go.orig
+++ pkg/proxy/pf/udp_conditional.go
@@ -0,0 +1,218 @@
+package pf
+
+// Candidate only: deliberately not called by reconciliation. A caller must
+// establish durable ownership and current source-class endpoint eligibility.
+import (
+	"context"
+	"encoding/binary"
+	"encoding/hex"
+	"errors"
+	"fmt"
+	"net/netip"
+	"strings"
+)
+
+const udpConditionalLimit = 64
+
+var errUDPConditionalUnsupported = errors.New("native conditional UDP ABI unsupported")
+var errUDPConditionalStale = errors.New("conditional UDP anchor fence stale")
+
+type udpConditionalMode uint8
+
+const (
+	udpConditionalInvalid udpConditionalMode = iota
+	udpConditionalDryRun
+	udpConditionalDelete
+)
+
+type udpConditionalOutcome uint32
+
+const (
+	udpConditionalUnknown udpConditionalOutcome = iota
+	udpConditionalDeleted
+	udpConditionalAbsent // Existence observation, never proof of prior deletion.
+	udpConditionalMismatch
+	udpConditionalStale
+	udpConditionalMatch
+)
+
+// Wire/stack endpoint ordering must come directly from the typed PF inventory;
+// this bridge does not infer original direction or ownership from addresses.
+type udpConditionalKey struct {
+	Addresses [2]netip.Addr
+	Ports     [2]uint16
+	RDomain   uint16
+}
+type udpConditionalState struct {
+	ID        uint64 // Host-order numeric ID, not the native uint64 network-order memory.
+	Creator   uint32 // Host-order numeric creator; zero is never substituted.
+	Interface string
+	Out       bool                 // false PF_IN; true PF_OUT, never PF_INOUT.
+	Keys      [2]udpConditionalKey // PF_SK_WIRE then PF_SK_STACK.
+}
+type udpConditionalBatch struct {
+	Anchor, RetiredOwner, Generation string
+	NoRules                          bool // Explicit empty/missing-anchor mode, never an error fallback.
+	Mode                             udpConditionalMode
+	States                           []udpConditionalState
+}
+
+// Byte arrays represent only network-order fields. The native wrapper uses the
+// actual C struct; Go layout/padding and unsafe syscall structure casts are avoided.
+type udpConditionalWireKey struct {
+	Addresses [2][4]byte
+	Ports     [2][2]byte
+	RDomain   uint16
+}
+type udpConditionalWire struct {
+	ID                   [8]byte
+	Creator              [4]byte
+	Keys                 [2]udpConditionalWireKey
+	Interface            [16]byte
+	Anchor               [1024]byte
+	Owner, Generation    [64]byte
+	Out, DryRun, NoRules bool
+}
+type udpConditionalSession interface {
+	acquire(string) (uint32, error)
+	conditional(udpConditionalWire, uint32) (udpConditionalOutcome, error)
+	end(uint32) error
+	close() error
+}
+
+func validUDPConditionalToken(s string) bool {
+	if len(s) != 40 || !strings.HasPrefix(s, "k8s-udp-") || strings.ToLower(s) != s {
+		return false
+	}
+	_, err := hex.DecodeString(s[8:])
+	return err == nil
+}
+func encodeUDPConditional(b udpConditionalBatch) ([]udpConditionalWire, error) {
+	if b.Mode != udpConditionalDryRun && b.Mode != udpConditionalDelete {
+		return nil, errors.New("explicit conditional mode required")
+	}
+	if len(b.States) == 0 || len(b.States) > udpConditionalLimit {
+		return nil, errors.New("conditional batch requires 1..64 candidates")
+	}
+	// Restrict this proxy bridge to its directly owned service anchor subtree.
+	if len(b.Anchor) >= 1024 || !strings.HasPrefix(b.Anchor, "cni-rdr/kube-svc-") {
+		return nil, errors.New("unowned conditional anchor")
+	}
+	leaf := strings.TrimPrefix(b.Anchor, "cni-rdr/")
+	for _, ch := range leaf {
+		if !(ch >= 'a' && ch <= 'z' || ch >= 'A' && ch <= 'Z' || ch >= '0' && ch <= '9' || ch == '_' || ch == '-' || ch == '.') {
+			return nil, errors.New("invalid conditional anchor")
+		}
+	}
+	if len(leaf) == len("kube-svc-") || !validUDPConditionalToken(b.RetiredOwner) {
+		return nil, errors.New("invalid retired ownership token")
+	}
+	if b.NoRules {
+		if b.Generation != "" {
+			return nil, errors.New("NO_RULES requires empty generation")
+		}
+	} else if !validUDPConditionalToken(b.Generation) || b.Generation == b.RetiredOwner {
+		return nil, errors.New("distinct current generation required")
+	}
+	out := make([]udpConditionalWire, len(b.States))
+	seen := make(map[[12]byte]bool, len(out))
+	for i, s := range b.States {
+		if s.ID == 0 || s.Creator == 0 || len(s.Interface) == 0 || len(s.Interface) >= 16 || strings.ContainsAny(s.Interface, "\x00\r\n") {
+			return nil, fmt.Errorf("invalid candidate %d identity/interface", i)
+		}
+		if s.Keys[0].RDomain != s.Keys[1].RDomain {
+			return nil, errors.New("cross-domain translation unsupported")
+		}
+		q := &out[i]
+		binary.BigEndian.PutUint64(q.ID[:], s.ID)
+		binary.BigEndian.PutUint32(q.Creator[:], s.Creator)
+		var identity [12]byte
+		copy(identity[:8], q.ID[:])
+		copy(identity[8:], q.Creator[:])
+		if seen[identity] {
+			return nil, errors.New("duplicate candidate identity")
+		}
+		seen[identity] = true
+		copy(q.Interface[:], s.Interface)
+		copy(q.Anchor[:], b.Anchor)
+		copy(q.Owner[:], b.RetiredOwner)
+		copy(q.Generation[:], b.Generation)
+		q.Out = s.Out
+		q.DryRun = b.Mode == udpConditionalDryRun
+		q.NoRules = b.NoRules
+		for k, key := range s.Keys {
+			q.Keys[k].RDomain = key.RDomain
+			for j, addr := range key.Addresses {
+				// Do not silently unmap IPv4-mapped IPv6 or infer a cross-family key.
+				if !addr.Is4() || key.Ports[j] == 0 {
+					return nil, fmt.Errorf("candidate %d requires exact IPv4/nonzero ports", i)
+				}
+				q.Keys[k].Addresses[j] = addr.As4()
+				binary.BigEndian.PutUint16(q.Keys[k].Ports[j][:], key.Ports[j])
+			}
+		}
+	}
+	return out, nil
+}
+
+// All conversion/validation completes before opening PF. At most one GETRULES
+// fence and 64 conditional calls occur on the same owned descriptor. No retries.
+// A syscall error stops the batch with that candidate Unknown; completed outcomes
+// remain available even if a later operation or cleanup fails. Unattempted suffix
+// entries are Unknown, never ABSENT. No state identifiers are persisted here.
+func runUDPConditional(ctx context.Context, b udpConditionalBatch, open func() (udpConditionalSession, error)) (out []udpConditionalOutcome, err error) {
+	requests, err := encodeUDPConditional(b)
+	if err != nil {
+		return nil, err
+	}
+	if ctx == nil {
+		return nil, errors.New("context required")
+	}
+	if err = ctx.Err(); err != nil {
+		return nil, err
+	}
+	session, err := open()
+	if err != nil {
+		return nil, err
+	}
+	out = make([]udpConditionalOutcome, len(requests))
+	var ticket uint32
+	held := false
+	defer func() {
+		if held {
+			if e := session.end(ticket); e != nil {
+				err = errors.Join(err, fmt.Errorf("DIOCXEND: %w", e))
+			}
+		}
+		// Close even after END failure; never retry close on a possibly reused fd.
+		if e := session.close(); e != nil {
+			err = errors.Join(err, fmt.Errorf("close PF: %w", e))
+		}
+	}()
+	if !b.NoRules {
+		ticket, err = session.acquire(b.Anchor)
+		if err != nil {
+			return out, fmt.Errorf("DIOCGETRULES: %w", err)
+		}
+		held = true
+		// Zero is not treated as "no ticket": successful GETRULES owns a transaction.
+	}
+	for i, q := range requests {
+		if err = ctx.Err(); err != nil {
+			return out, err
+		}
+		value, e := session.conditional(q, ticket)
+		if e != nil {
+			return out, fmt.Errorf("conditional candidate %d: %w", i, e)
+		}
+		if value < udpConditionalDeleted || value > udpConditionalMatch ||
+			(q.DryRun && value == udpConditionalDeleted) || (!q.DryRun && value == udpConditionalMatch) {
+			return out, fmt.Errorf("invalid conditional outcome %d", value)
+		}
+		out[i] = value
+		if value == udpConditionalStale {
+			return out, errUDPConditionalStale
+		}
+	}
+	return out, nil
+}
