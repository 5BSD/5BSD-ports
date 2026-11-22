--- pkg/proxy/pf/udp_inventory.go.orig
+++ pkg/proxy/pf/udp_inventory.go
@@ -0,0 +1,193 @@
+package pf
+
+import (
+	"bytes"
+	"context"
+	"encoding/binary"
+	"errors"
+	"fmt"
+	"net/netip"
+)
+
+const udpInventoryInitial = 1024
+
+// Representability bound, not a policy state-count ceiling. Native record is264 bytes.
+const udpInventoryMaximum = int(^uint(0)>>1) / 264
+
+var errUDPInventoryUnsupported = errors.New("native PF inventory unavailable")
+
+// Bytes copied from native fields, not an invented serialized kernel ABI.
+// IDs, ports and routing domains are network order in pfsync_state export.
+type udpInventoryRaw struct {
+	ID                  [8]byte
+	Creator             [4]byte
+	Interface           [16]byte
+	Protocol, Direction uint8
+	Family              [2]uint8 // normalized4/6 by the native field reader
+	Address             [2][2][16]byte
+	Port                [2][2][2]byte
+	RDomain             [2][2]byte
+}
+type udpInventoryRead struct {
+	Rows  []udpInventoryRaw
+	Count int
+}
+type udpInventorySession interface {
+	creator(context.Context) (uint32, error)
+	size(context.Context) (int, error)
+	read(context.Context, int) (udpInventoryRead, error)
+	close() error
+}
+
+func decodeUDPInventory(raw udpInventoryRaw) (udpObservedState, error) {
+	s := udpObservedState{ID: binary.BigEndian.Uint64(raw.ID[:]), Creator: binary.BigEndian.Uint32(raw.Creator[:]), Protocol: raw.Protocol, Direction: raw.Direction}
+	end := bytes.IndexByte(raw.Interface[:], 0)
+	if end < 0 {
+		return s, fmt.Errorf("unterminated PF inventory interface")
+	}
+	s.Interface = string(raw.Interface[:end])
+	keys := [2]*udpObservedKey{&s.Wire, &s.Stack}
+	for i, key := range keys {
+		key.RoutingDomain = binary.BigEndian.Uint16(raw.RDomain[i][:])
+		for j := range key.Address {
+			var addr netip.Addr
+			switch raw.Family[i] {
+			case 4:
+				var a [4]byte
+				copy(a[:], raw.Address[i][j][:4])
+				addr = netip.AddrFrom4(a)
+			case 6:
+				addr = netip.AddrFrom16(raw.Address[i][j])
+			default:
+				return s, fmt.Errorf("unknown PF inventory address family")
+			}
+			key.Address[j] = netip.AddrPortFrom(addr, binary.BigEndian.Uint16(raw.Port[i][j][:]))
+		}
+	}
+	return s, nil
+}
+
+// Full buffers are not evidence of completeness: retry with bounded doubling.
+// A non-full successful enumeration is still not atomic with PF rule/state
+// mutation. Cancellation cannot interrupt an in-flight ioctl.
+func runUDPInventory(ctx context.Context, initial, maximum int, open func() (udpInventorySession, error)) (out udpPlanInventory, err error) {
+	if ctx == nil || open == nil || initial <= 0 || maximum < initial || maximum > udpInventoryMaximum {
+		return out, fmt.Errorf("invalid inventory bounds/context")
+	}
+	if err = ctx.Err(); err != nil {
+		return out, err
+	}
+	session, err := open()
+	if err != nil {
+		return out, err
+	}
+	if session == nil {
+		return out, fmt.Errorf("inventory opener returned nil session")
+	}
+	defer func() {
+		err = errors.Join(err, session.close(), ctx.Err())
+		if err != nil {
+			out = udpPlanInventory{}
+		}
+	}()
+	if err = ctx.Err(); err != nil {
+		return out, err
+	}
+	creator, err := session.creator(ctx)
+	if err != nil {
+		return out, err
+	}
+	if err = ctx.Err(); err != nil {
+		return out, err
+	}
+	if creator == 0 {
+		return out, fmt.Errorf("zero local PF creator")
+	}
+	capacity, e := inventoryCapacity(ctx, session, initial, maximum)
+	if e != nil {
+		return out, e
+	}
+	for {
+		if err = ctx.Err(); err != nil {
+			return out, err
+		}
+		raw, e := session.read(ctx, capacity)
+		if e != nil {
+			return out, e
+		}
+		if err = ctx.Err(); err != nil {
+			return out, err
+		}
+		if raw.Count < 0 || raw.Count > capacity {
+			return out, fmt.Errorf("inventory returned more rows than capacity")
+		}
+		if raw.Count == capacity {
+			if capacity == maximum {
+				return out, fmt.Errorf("inventory full at bounded maximum; incomplete")
+			}
+			next := maximum
+			if capacity <= maximum/2 {
+				next = capacity * 2
+			}
+			capacity, e = inventoryCapacity(ctx, session, next, maximum)
+			if e != nil {
+				return out, e
+			}
+			continue
+		}
+		if len(raw.Rows) != raw.Count {
+			return out, fmt.Errorf("inventory row/count mismatch")
+		}
+		states := make([]udpObservedState, len(raw.Rows))
+		for i, r := range raw.Rows {
+			if i%256 == 0 {
+				if err = ctx.Err(); err != nil {
+					return out, err
+				}
+			}
+			states[i], err = decodeUDPInventory(r)
+			if err != nil {
+				return out, err
+			}
+		}
+		if err = ctx.Err(); err != nil {
+			return out, err
+		}
+		after, e := session.creator(ctx)
+		if e != nil {
+			return out, e
+		}
+		if err = ctx.Err(); err != nil {
+			return out, err
+		}
+		if after != creator {
+			return out, fmt.Errorf("local PF creator changed during inventory")
+		}
+		return udpPlanInventory{States: states, Complete: true, LocalCreator: creator}, nil
+	}
+}
+
+// A size query is only a hint; the actual export must still be non-full.
+func inventoryCapacity(ctx context.Context, session udpInventorySession, minimum, maximum int) (int, error) {
+	if err := ctx.Err(); err != nil {
+		return 0, err
+	}
+	n, err := session.size(ctx)
+	if err != nil {
+		return 0, err
+	}
+	if err = ctx.Err(); err != nil {
+		return 0, err
+	}
+	if n < 0 || n > maximum {
+		return 0, fmt.Errorf("PF inventory size outside representable bounds")
+	}
+	capacity := maximum
+	if n <= maximum/2 {
+		capacity = n * 2
+	}
+	if capacity < minimum {
+		capacity = minimum
+	}
+	return capacity, nil
+}
