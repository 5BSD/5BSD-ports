--- pkg/proxy/pf/udp_service_cleanup.go.orig
+++ pkg/proxy/pf/udp_service_cleanup.go
@@ -0,0 +1,158 @@
+package pf
+
+import (
+	"context"
+	"fmt"
+	"net"
+	"net/netip"
+
+	v1 "k8s.io/api/core/v1"
+	"k8s.io/kubernetes/pkg/proxy"
+)
+
+// Build this only after a successful PF rules sync, while holding Proxier.mu.
+// Like pinned upstream conntrack cleanup, established flows retain all serving
+// endpoints, irrespective of topology/Local/terminating policy. Empty/deleted
+// Services are omitted. A recreated nonempty Service re-evaluates the original
+// frontend against its CURRENT endpoints, never a previous UID's endpoints.
+func udpServingClusterIPs(services proxy.ServicePortMap, endpoints proxy.EndpointsMap, nodeIPs []net.IP) (map[netip.AddrPort]map[netip.AddrPort]bool, int, error) {
+	out := make(map[netip.AddrPort]map[netip.AddrPort]bool)
+	unsupportedNodeIPs := 0
+	for name, svc := range services {
+		if svc.Protocol() != v1.ProtocolUDP {
+			continue
+		}
+		ip, ok := netip.AddrFromSlice(svc.ClusterIP())
+		if !ok {
+			continue
+		}
+		ip = ip.Unmap()
+		if ip.Is6() && !ip.IsGlobalUnicast() {
+			return nil, 0, fmt.Errorf("unsupported scoped or non-unicast IPv6 Service address")
+		}
+		if svc.Port() < 1 || svc.Port() > 65535 {
+			return nil, 0, fmt.Errorf("invalid UDP Service port")
+		}
+		serving := map[netip.AddrPort]bool{}
+		for _, ep := range endpoints[name] {
+			if !ep.IsServing() {
+				continue
+			}
+			addr, err := netip.ParseAddr(ep.IP())
+			if err != nil || addr.Unmap().Is4() != ip.Is4() || (addr.Is6() && !addr.Is4In6() && !addr.IsGlobalUnicast()) || ep.Port() < 1 || ep.Port() > 65535 {
+				return nil, 0, fmt.Errorf("invalid UDP serving endpoint")
+			}
+			serving[netip.AddrPortFrom(addr.Unmap(), uint16(ep.Port()))] = true
+		}
+		if len(serving) == 0 {
+			continue
+		}
+		key := netip.AddrPortFrom(ip.Unmap(), uint16(svc.Port()))
+		if _, duplicate := out[key]; duplicate {
+			return nil, 0, fmt.Errorf("ambiguous UDP Service frontend")
+		}
+		out[key] = serving
+		if svc.NodePort() != 0 {
+			if svc.NodePort() < 1 || svc.NodePort() > 65535 {
+				return nil, 0, fmt.Errorf("invalid NodePort")
+			}
+			for _, nodeIP := range nodeIPs {
+				addr, valid := netip.AddrFromSlice(nodeIP)
+				if !valid {
+					continue
+				}
+				addr = addr.Unmap()
+				if addr.Is4() != ip.Is4() || addr.IsLoopback() {
+					continue
+				}
+				if addr.Is6() && !addr.IsGlobalUnicast() {
+					unsupportedNodeIPs++
+					continue
+				}
+				np := netip.AddrPortFrom(addr, uint16(svc.NodePort()))
+				if _, duplicate := out[np]; duplicate {
+					return nil, 0, fmt.Errorf("ambiguous NodePort frontend")
+				}
+				out[np] = serving
+			}
+		}
+	}
+	return out, unsupportedNodeIPs, nil
+}
+
+// Existing DIOCKILLSTATES deletes by exact ID+creator, NOT by atomic tuple
+// comparison. Selection assumes the ordinary exclusive Kubernetes Service IP
+// ownership model. It cannot prove retained match-rule ownership against an
+// administrator/pfsync importer racing ID reuse; there is no broad-kill fallback.
+type udpExistingStateID struct {
+	ID      uint64
+	Creator uint32
+}
+type udpExistingCleanupResult struct{ Selected, Deleted, Unsupported int }
+
+func cleanupUDPClusterIPs(ctx context.Context, serving map[netip.AddrPort]map[netip.AddrPort]bool,
+	inventory func(context.Context) (udpPlanInventory, error),
+	remove func(context.Context, []udpExistingStateID) (int, error)) (udpExistingCleanupResult, error) {
+	result := udpExistingCleanupResult{}
+	if ctx == nil || inventory == nil || remove == nil {
+		return result, fmt.Errorf("missing cleanup dependency")
+	}
+	if len(serving) == 0 {
+		return result, nil
+	}
+	if err := ctx.Err(); err != nil {
+		return result, err
+	}
+	snapshot, err := inventory(ctx)
+	if err != nil {
+		return result, err
+	}
+	if !snapshot.Complete || snapshot.LocalCreator == 0 {
+		return result, fmt.Errorf("incomplete PF inventory")
+	}
+	ids := []udpExistingStateID{}
+	seen := map[udpExistingStateID]bool{}
+	for _, s := range snapshot.States {
+		if err := ctx.Err(); err != nil {
+			return result, err
+		}
+		if s.Protocol != 17 {
+			continue
+		}
+		// pf_state_key_setup assigns original key to wire on PF_IN, stack
+		// on PF_OUT; destination slot follows packet direction. Source NAT
+		// does not change the Service frontend/backend identity.
+		dst, backend := s.Wire.Address[1], s.Stack.Address[1]
+		if s.Direction == 2 {
+			dst, backend = s.Stack.Address[0], s.Wire.Address[0]
+		}
+		endpoints, relevant := serving[dst]
+		if !relevant {
+			continue
+		}
+		if (s.Direction != 1 && s.Direction != 2) || s.Creator != snapshot.LocalCreator || s.ID == 0 || s.Wire.RoutingDomain != 0 || s.Stack.RoutingDomain != 0 || !backend.Addr().IsValid() || (backend.Addr().Is6() && !backend.Addr().IsGlobalUnicast()) || backend.Addr().Unmap().Is4() != dst.Addr().Unmap().Is4() {
+			result.Unsupported++
+			continue
+		}
+		// No observed DNAT is not enough ownership evidence for this first scope.
+		if backend == dst {
+			result.Unsupported++
+			continue
+		}
+		if endpoints[backend] {
+			continue
+		}
+		id := udpExistingStateID{s.ID, s.Creator}
+		if seen[id] {
+			return result, fmt.Errorf("duplicate PF state identity")
+		}
+		seen[id] = true
+		ids = append(ids, id)
+	}
+	result.Selected = len(ids)
+	if len(ids) == 0 {
+		return result, nil
+	}
+	result.Deleted, err = remove(ctx, ids)
+	return result, err
+}
