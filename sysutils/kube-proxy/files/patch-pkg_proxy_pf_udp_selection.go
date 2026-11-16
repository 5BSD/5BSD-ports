--- pkg/proxy/pf/udp_selection.go.orig
+++ pkg/proxy/pf/udp_selection.go
@@ -0,0 +1,300 @@
+package pf
+
+// Pure policy projection/selection only: no PF syscall or deletion operation.
+import (
+	"encoding/hex"
+	"fmt"
+	"net"
+	"net/netip"
+	"strings"
+
+	v1 "k8s.io/api/core/v1"
+	"k8s.io/kubernetes/pkg/proxy"
+	proxyutil "k8s.io/kubernetes/pkg/proxy/util"
+)
+
+// Durable provenance belongs to schema2 journal commit/readback, NOT History.
+// Backends preserve selected-pool order because reflection rule order is part
+// of the exact journaled rule program. No raw state identities belong here.
+type udpInstalledPolicy struct {
+	Version       int              `json:"version"`
+	Kind          string           `json:"kind"`
+	Boot          string           `json:"boot"`
+	Anchor        string           `json:"anchor"`
+	Revision      udpRevision      `json:"revision"`
+	Fingerprint   string           `json:"fingerprint"`
+	Frontend      netip.AddrPort   `json:"frontend"`
+	Backends      []netip.AddrPort `json:"backends"`
+	LocalBackends []netip.AddrPort `json:"local_backends"`
+	LocalPodCIDR  netip.Prefix     `json:"local_pod_cidr"`
+	NodeIP        netip.Addr       `json:"node_ip"`
+}
+
+func cloneUDPInstalledPolicy(p udpInstalledPolicy) udpInstalledPolicy {
+	p.Backends = append([]netip.AddrPort(nil), p.Backends...)
+	p.LocalBackends = append([]netip.AddrPort(nil), p.LocalBackends...)
+	return p
+}
+
+type udpProjectionService struct {
+	proxy.ServicePort
+	frontend netip.AddrPort
+}
+
+func (s udpProjectionService) ClusterIP() net.IP         { return net.IP(s.frontend.Addr().AsSlice()) }
+func (s udpProjectionService) Port() int                 { return int(s.frontend.Port()) }
+func (s udpProjectionService) NodePort() int             { return 0 }
+func (s udpProjectionService) InternalPolicyLocal() bool { return false }
+
+type udpProjectionEndpoint struct {
+	proxy.Endpoint
+	address netip.AddrPort
+}
+
+func (e udpProjectionEndpoint) IP() string { return e.address.Addr().String() }
+func (e udpProjectionEndpoint) Port() int  { return int(e.address.Port()) }
+func udpProjectionEndpoints(pool []netip.AddrPort) []proxy.Endpoint {
+	out := make([]proxy.Endpoint, 0, len(pool))
+	for _, ep := range pool {
+		out = append(out, udpProjectionEndpoint{address: ep})
+	}
+	return out
+}
+func udpProjectedRules(p udpInstalledPolicy) string {
+	if p.Kind == "absent" {
+		return canonicalUDPRules("")
+	}
+	renderer := &Proxier{pfData: proxyutil.NewLineBuffer(), nodeIP: net.IP(p.NodeIP.AsSlice())}
+	renderer.writePolicyRules("inet", "udp", udpProjectionService{frontend: p.Frontend}, nil,
+		udpProjectionEndpoints(p.Backends), udpProjectionEndpoints(p.LocalBackends))
+	return canonicalUDPRules(renderer.pfData.String())
+}
+func udpIPv4Endpoint(ep netip.AddrPort) bool {
+	return ep.IsValid() && ep.Addr().Is4() && ep.Addr().IsGlobalUnicast() && ep.Port() != 0
+}
+func validateUDPInstalledPolicy(p udpInstalledPolicy) error {
+	if p.Version != 2 || p.Boot == "" || (p.Kind != "cluster-ip" && p.Kind != "absent") {
+		return fmt.Errorf("unsupported UDP projection version/kind")
+	}
+	if raw, err := hex.DecodeString(p.Fingerprint); err != nil || len(raw) != 32 {
+		return fmt.Errorf("invalid installed rule fingerprint")
+	}
+	record := &udpAnchorRecord{History: []udpRevision{p.Revision}, Active: 0, Pending: -1, Fingerprint: p.Fingerprint}
+	if err := validateUDPJournal(udpJournalData{Version: 1, Boot: p.Boot, Anchors: map[string]*udpAnchorRecord{p.Anchor: record}}, p.Boot); err != nil {
+		return err
+	}
+	if p.Kind == "absent" {
+		if p.Frontend != (netip.AddrPort{}) || p.NodeIP != (netip.Addr{}) || p.LocalPodCIDR != (netip.Prefix{}) || len(p.Backends) != 0 || len(p.LocalBackends) != 0 || p.Revision.Rules != canonicalUDPRules("") {
+			return fmt.Errorf("absent policy must contain no frontend, source scope or rules")
+		}
+		return nil
+	}
+	if !udpIPv4Endpoint(p.Frontend) || !p.NodeIP.Is4() || !p.NodeIP.IsGlobalUnicast() ||
+		!p.LocalPodCIDR.IsValid() || !p.LocalPodCIDR.Addr().Is4() || p.LocalPodCIDR != p.LocalPodCIDR.Masked() || p.LocalPodCIDR.Bits() == 0 ||
+		p.LocalPodCIDR.Contains(p.NodeIP) || p.LocalPodCIDR.Contains(p.Frontend.Addr()) {
+		return fmt.Errorf("unsupported UDP projection identity/address/source scope")
+	}
+	for _, pool := range [][]netip.AddrPort{p.Backends, p.LocalBackends} {
+		if len(pool) > 4096 {
+			return fmt.Errorf("UDP projection endpoint bound")
+		}
+		seen := map[netip.AddrPort]bool{}
+		for _, ep := range pool {
+			if !udpIPv4Endpoint(ep) || !p.LocalPodCIDR.Contains(ep.Addr()) || seen[ep] || ep.Port() != pool[0].Port() {
+				return fmt.Errorf("unsupported/ambiguous UDP projection endpoint pool")
+			}
+			seen[ep] = true
+		}
+	}
+	if udpProjectedRules(p) != p.Revision.Rules {
+		return fmt.Errorf("UDP projection does not reproduce installed rules")
+	}
+	return nil
+}
+
+// Inputs must be the same categorized endpoint lists used for the successful
+// reconciliation, not raw EndpointSlices. localPodCIDR is the actual node PodCIDR;
+// the proxier's detector may instead cover the entire cluster and is insufficient.
+func captureUDPInstalledPolicy(j *udpJournal, anchor, uid string, p *Proxier, svc proxy.ServicePort,
+	cluster, local []proxy.Endpoint, localPodCIDR netip.Prefix, observed string) (udpInstalledPolicy, error) {
+	var out udpInstalledPolicy
+	if j == nil || j.blocked {
+		return out, fmt.Errorf("blocked or missing journal")
+	}
+	if err := validateUDPJournal(j.data, j.data.Boot); err != nil {
+		return out, err
+	}
+	r := j.data.Anchors[anchor]
+	if r == nil || r.Pending != -1 || r.Active < 0 || r.History[r.Active].UID != uid || r.Fingerprint != ruleFingerprint(observed) {
+		return out, fmt.Errorf("UDP projection requires committed active generation/readback")
+	}
+	return projectUDPInstalledPolicy(j.data.Boot, anchor, r.History[r.Active], p, svc, cluster, local, localPodCIDR, r.Fingerprint)
+}
+
+// Prospective projection is NOT installed provenance. The journal must persist it
+// with intent before load, then commit it only after successful rule readback.
+func projectUDPInstalledPolicy(boot, anchor string, revision udpRevision, p *Proxier, svc proxy.ServicePort,
+	cluster, local []proxy.Endpoint, localPodCIDR netip.Prefix, fingerprint string) (udpInstalledPolicy, error) {
+	var out udpInstalledPolicy
+	if p == nil || svc == nil || svc.Protocol() != v1.ProtocolUDP || svc.InternalPolicyLocal() || svc.NodePort() != 0 || svc.ExternallyAccessible() || len(svc.ExternalIPs()) != 0 || len(svc.LoadBalancerVIPs()) != 0 || (svc.SessionAffinityType() != "" && svc.SessionAffinityType() != v1.ServiceAffinityNone) {
+		return out, fmt.Errorf("unsupported UDP effective policy")
+	}
+	frontend, err := netip.ParseAddr(svc.ClusterIP().String())
+	if err != nil {
+		return out, err
+	}
+	node, err := netip.ParseAddr(p.nodeIP.String())
+	if err != nil {
+		return out, err
+	}
+	if svc.Port() < 1 || svc.Port() > 65535 {
+		return out, fmt.Errorf("invalid Service port")
+	}
+	out = udpInstalledPolicy{Version: 2, Kind: "cluster-ip", Boot: boot, Anchor: anchor, Revision: revision, Fingerprint: fingerprint,
+		Frontend: netip.AddrPortFrom(frontend, uint16(svc.Port())), NodeIP: node, LocalPodCIDR: localPodCIDR}
+	for i, pool := range [][]proxy.Endpoint{cluster, local} {
+		selected, _, _ := policyPool(pool)
+		for _, ep := range selected {
+			address, err := netip.ParseAddr(ep.IP())
+			if err != nil {
+				return udpInstalledPolicy{}, err
+			}
+			if ep.Port() < 1 || ep.Port() > 65535 {
+				return udpInstalledPolicy{}, fmt.Errorf("invalid endpoint port")
+			}
+			value := netip.AddrPortFrom(address, uint16(ep.Port()))
+			if i == 0 {
+				out.Backends = append(out.Backends, value)
+			} else {
+				out.LocalBackends = append(out.LocalBackends, value)
+			}
+		}
+	}
+	if err := validateUDPInstalledPolicy(out); err != nil {
+		return udpInstalledPolicy{}, err
+	}
+	return cloneUDPInstalledPolicy(out), nil
+}
+
+// Absent means the Service anchor has no rules, not a Service with zero endpoints.
+// Revision still identifies durable intent; NO_RULES has no current PF rule label.
+func newUDPAbsentPolicy(boot, anchor string, revision udpRevision, fingerprint string) (udpInstalledPolicy, error) {
+	p := udpInstalledPolicy{Version: 2, Kind: "absent", Boot: boot, Anchor: anchor, Revision: revision, Fingerprint: fingerprint}
+	if err := validateUDPInstalledPolicy(p); err != nil {
+		return udpInstalledPolicy{}, err
+	}
+	return p, nil
+}
+
+// Exact host-order typed inventory, not pfctl text. Native bridge must normalize
+// PF_IN as wire[0]=source, wire[1]=frontend, stack[1]=backend; preserve both keys.
+type udpObservedKey struct {
+	Address       [2]netip.AddrPort
+	RoutingDomain uint16
+}
+type udpObservedState struct {
+	ID          uint64
+	Creator     uint32
+	Protocol    uint8
+	Direction   uint8 // PF_IN=1 only in this first scope
+	Interface   string
+	Wire, Stack udpObservedKey
+}
+type udpStateSelection struct {
+	Kind                       string // preserve, unsupported, conditional-owner-check
+	Reason                     string
+	NoRules                    bool
+	RetiredToken, CurrentToken string
+}
+
+// Projections must come from schema2 successfully committed installation records.
+// Merely finding a token in v1 History is NOT proof of installation.
+// A tuple candidate is not ownership proof: DIOCUDPSTATECOND must still compare
+// the exact retained RDR label, local creator, keys, interface and same-fd fence.
+type udpSelectionPolicy struct {
+	current, retired udpInstalledPolicy
+	eligible, former map[netip.AddrPort]bool
+}
+
+// Validate/render once per generation pair, not once per enumerated PF state.
+func newUDPSelectionPolicy(current, retired udpInstalledPolicy) (*udpSelectionPolicy, error) {
+	for _, p := range []udpInstalledPolicy{current, retired} {
+		if err := validateUDPInstalledPolicy(p); err != nil {
+			return nil, err
+		}
+	}
+	if current.Boot != retired.Boot || current.Anchor != retired.Anchor || (current.Kind == "cluster-ip" && retired.Kind == "cluster-ip" && (current.LocalPodCIDR != retired.LocalPodCIDR || current.NodeIP != retired.NodeIP)) {
+		return nil, fmt.Errorf("boot/anchor/source scope changed")
+	}
+	out := &udpSelectionPolicy{current: cloneUDPInstalledPolicy(current), retired: cloneUDPInstalledPolicy(retired),
+		eligible: map[netip.AddrPort]bool{}, former: map[netip.AddrPort]bool{}}
+	for _, ep := range current.Backends {
+		out.eligible[ep] = true
+	}
+	for _, ep := range retired.Backends {
+		out.former[ep] = true
+	}
+	return out, nil
+}
+
+func (p *udpSelectionPolicy) selectState(state udpObservedState, localCreator uint32) udpStateSelection {
+	current, retired := p.current, p.retired
+	result := udpStateSelection{Kind: "unsupported"}
+	preserve := func(why string) udpStateSelection { return udpStateSelection{Kind: "preserve", Reason: why} }
+	if current.Revision.Token == retired.Revision.Token {
+		return preserve("generation still active")
+	}
+	if retired.Kind == "absent" {
+		return preserve("retired absent policy has no translation")
+	}
+	if state.Protocol != 17 {
+		return preserve("not UDP")
+	}
+	if state.Direction != 1 || state.Wire.RoutingDomain != 0 || state.Stack.RoutingDomain != 0 {
+		result.Reason = "unsupported direction/routing domain"
+		return result
+	}
+	if state.ID == 0 || localCreator == 0 || state.Creator == 0 || len(state.Interface) == 0 || len(state.Interface) >= 16 || strings.ContainsAny(state.Interface, "\x00\n") {
+		result.Reason = "invalid exact state identity"
+		return result
+	}
+	if state.Creator != localCreator {
+		return preserve("foreign creator")
+	}
+	for _, key := range []udpObservedKey{state.Wire, state.Stack} {
+		for _, ep := range key.Address {
+			if !udpIPv4Endpoint(ep) {
+				result.Reason = "unsupported state address"
+				return result
+			}
+		}
+	}
+	if state.Wire.Address[1] != retired.Frontend {
+		return preserve("not retired Service frontend")
+	}
+	if state.Wire.Address[0] != state.Stack.Address[0] {
+		result.Reason = "source translation/multistage unsupported"
+		return result
+	}
+	source, backend := state.Wire.Address[0].Addr(), state.Stack.Address[1]
+	if !retired.LocalPodCIDR.Contains(source) || source == retired.NodeIP {
+		return preserve("outside local Pod source class")
+	}
+	if source == backend.Addr() {
+		result.Reason = "hairpin/multistage unsupported"
+		return result
+	}
+	if !p.former[backend] {
+		return preserve("not former effective endpoint")
+	}
+	// UID recreation does not make an otherwise currently eligible mapping stale.
+	// A genuinely withdrawn old-UID backend still requires its old immutable owner.
+	if current.Kind == "cluster-ip" && state.Wire.Address[1] == current.Frontend && p.eligible[backend] {
+		return preserve("endpoint currently eligible")
+	}
+	if current.Kind == "absent" {
+		return udpStateSelection{Kind: "conditional-owner-check", Reason: "Service absent", RetiredToken: retired.Revision.Token, NoRules: true}
+	}
+	return udpStateSelection{Kind: "conditional-owner-check", Reason: "former effective endpoint no longer eligible",
+		RetiredToken: retired.Revision.Token, CurrentToken: current.Revision.Token}
+}
