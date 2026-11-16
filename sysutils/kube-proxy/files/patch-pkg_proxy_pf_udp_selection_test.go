--- pkg/proxy/pf/udp_selection_test.go.orig
+++ pkg/proxy/pf/udp_selection_test.go
@@ -0,0 +1,336 @@
+package pf
+
+import (
+	"net"
+	"net/netip"
+	"strings"
+	"testing"
+
+	v1 "k8s.io/api/core/v1"
+)
+
+func selectionPolicy(token string, addresses ...string) udpInstalledPolicy {
+	p := udpInstalledPolicy{Version: 2, Kind: "cluster-ip", Boot: "boot", Anchor: "kube-svc-test", Revision: udpRevision{UID: "uid1", Token: "k8s-udp-" + strings.Repeat(token, 32)},
+		Frontend: netip.MustParseAddrPort("10.96.0.20:80"), LocalPodCIDR: netip.MustParsePrefix("10.244.1.0/24"), NodeIP: netip.MustParseAddr("172.30.55.2")}
+	for _, address := range addresses {
+		p.Backends = append(p.Backends, netip.MustParseAddrPort(address))
+	}
+	p.LocalBackends = append([]netip.AddrPort(nil), p.Backends...)
+	p.Revision.Rules = udpProjectedRules(p)
+	p.Fingerprint = ruleFingerprint(labeledUDPRules(p.Revision))
+	return p
+}
+func selectionState() udpObservedState {
+	source := netip.MustParseAddrPort("10.244.1.4:41000")
+	return udpObservedState{ID: 1, Creator: 2, Protocol: 17, Direction: 1, Interface: "vtnet0",
+		Wire:  udpObservedKey{Address: [2]netip.AddrPort{source, netip.MustParseAddrPort("10.96.0.20:80")}},
+		Stack: udpObservedKey{Address: [2]netip.AddrPort{source, netip.MustParseAddrPort("10.244.1.8:8080")}}}
+}
+func TestUDPSelectorEffectiveEndpointWithdrawal(t *testing.T) {
+	old := selectionPolicy("a", "10.244.1.8:8080")
+	for _, tc := range []struct {
+		name    string
+		current udpInstalledPolicy
+		want    string
+	}{
+		{"withdrawn", selectionPolicy("b", "10.244.1.9:8080"), "conditional-owner-check"},
+		{"empty", selectionPolicy("b"), "conditional-owner-check"},
+		{"eligible", selectionPolicy("b", "10.244.1.8:8080"), "preserve"},
+		{"port-changed", selectionPolicy("b", "10.244.1.8:9090"), "conditional-owner-check"},
+		{"reappeared", selectionPolicy("c", "10.244.1.8:8080"), "preserve"},
+		{"still-active", old, "preserve"},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			selector, err := newUDPSelectionPolicy(tc.current, old)
+			if err != nil {
+				t.Fatal(err)
+			}
+			got := selector.selectState(selectionState(), 2)
+			if got.Kind != tc.want {
+				t.Fatalf("got %+v want %s", got, tc.want)
+			}
+			if got.Kind == "conditional-owner-check" && (got.RetiredToken != old.Revision.Token || got.CurrentToken != tc.current.Revision.Token) {
+				t.Fatal("owner/fence tokens lost")
+			}
+		})
+	}
+}
+func TestUDPSelectorPreservesOtherTraffic(t *testing.T) {
+	selector, err := newUDPSelectionPolicy(selectionPolicy("b"), selectionPolicy("a", "10.244.1.8:8080"))
+	if err != nil {
+		t.Fatal(err)
+	}
+	cases := []struct {
+		name, want string
+		change     func(*udpObservedState)
+	}{
+		{"tcp", "preserve", func(s *udpObservedState) { s.Protocol = 6 }},
+		{"foreign-creator", "preserve", func(s *udpObservedState) { s.Creator = 3 }},
+		{"direct-pod", "preserve", func(s *udpObservedState) { s.Wire.Address[1] = s.Stack.Address[1] }},
+		{"other-frontend-port", "preserve", func(s *udpObservedState) { s.Wire.Address[1] = netip.MustParseAddrPort("10.96.0.20:81") }},
+		{"unknown-backend", "preserve", func(s *udpObservedState) { s.Stack.Address[1] = netip.MustParseAddrPort("10.244.1.10:8080") }},
+		{"other-backend-port", "preserve", func(s *udpObservedState) { s.Stack.Address[1] = netip.MustParseAddrPort("10.244.1.8:9090") }},
+		{"remote-source", "preserve", func(s *udpObservedState) {
+			s.Wire.Address[0] = netip.MustParseAddrPort("10.244.2.4:41000")
+			s.Stack.Address[0] = s.Wire.Address[0]
+		}},
+		{"node-source", "preserve", func(s *udpObservedState) {
+			s.Wire.Address[0] = netip.MustParseAddrPort("172.30.55.2:41000")
+			s.Stack.Address[0] = s.Wire.Address[0]
+		}},
+		{"outbound", "unsupported", func(s *udpObservedState) { s.Direction = 2 }},
+		{"source-nat", "unsupported", func(s *udpObservedState) { s.Stack.Address[0] = netip.MustParseAddrPort("172.30.55.2:41000") }},
+		{"hairpin", "unsupported", func(s *udpObservedState) {
+			s.Wire.Address[0] = netip.MustParseAddrPort("10.244.1.8:41000")
+			s.Stack.Address[0] = s.Wire.Address[0]
+		}},
+		{"rdomain", "unsupported", func(s *udpObservedState) { s.Stack.RoutingDomain = 1 }},
+		{"ipv6", "unsupported", func(s *udpObservedState) { s.Stack.Address[1] = netip.MustParseAddrPort("[fd00::8]:8080") }},
+		{"zero-id", "unsupported", func(s *udpObservedState) { s.ID = 0 }},
+		{"bad-interface", "unsupported", func(s *udpObservedState) { s.Interface = "vtnet0\x00foreign" }},
+	}
+	for _, tc := range cases {
+		t.Run(tc.name, func(t *testing.T) {
+			s := selectionState()
+			tc.change(&s)
+			got := selector.selectState(s, 2)
+			if got.Kind != tc.want {
+				t.Fatalf("got %+v want %s", got, tc.want)
+			}
+		})
+	}
+}
+func TestUDPSelectorUIDReuseAndProjectionBinding(t *testing.T) {
+	old := selectionPolicy("a", "10.244.1.8:8080")
+	for _, eligible := range []bool{false, true} {
+		current := selectionPolicy("b")
+		if eligible {
+			current = selectionPolicy("b", "10.244.1.8:8080")
+		}
+		current.Revision.UID = "replacement"
+		selector, err := newUDPSelectionPolicy(current, old)
+		if err != nil {
+			t.Fatal(err)
+		}
+		got := selector.selectState(selectionState(), 2)
+		want := "conditional-owner-check"
+		if eligible {
+			want = "preserve"
+		}
+		if got.Kind != want {
+			t.Fatalf("UID reuse: %+v", got)
+		}
+	}
+	for _, mutate := range []func(*udpInstalledPolicy){
+		func(p *udpInstalledPolicy) { p.Boot = "different" }, func(p *udpInstalledPolicy) { p.Anchor = "kube-svc-other" },
+		func(p *udpInstalledPolicy) { p.LocalPodCIDR = netip.MustParsePrefix("10.244.0.0/16") },
+		func(p *udpInstalledPolicy) { p.Backends[0] = netip.MustParseAddrPort("10.244.1.10:8080") },
+		func(p *udpInstalledPolicy) { p.Revision.Rules += "match in inet proto udp from any to any\n" },
+		func(p *udpInstalledPolicy) { p.Version = 3 },
+	} {
+		current := selectionPolicy("b", "10.244.1.9:8080")
+		mutate(&current)
+		if _, err := newUDPSelectionPolicy(current, old); err == nil {
+			t.Fatal("unbound projection accepted")
+		}
+	}
+}
+func TestUDPSelectorImmutablePreparedPolicy(t *testing.T) {
+	current := selectionPolicy("b", "10.244.1.9:8080")
+	old := selectionPolicy("a", "10.244.1.8:8080")
+	selector, err := newUDPSelectionPolicy(current, old)
+	if err != nil {
+		t.Fatal(err)
+	}
+	current.Backends[0] = old.Backends[0]
+	old.Backends[0] = netip.MustParseAddrPort("10.244.1.10:8080")
+	if selector.selectState(selectionState(), 2).Kind != "conditional-owner-check" {
+		t.Fatal("caller mutation changed immutable selection")
+	}
+}
+
+type selectionService struct {
+	udpProjectionService
+	local    bool
+	protocol v1.Protocol
+}
+
+func (s selectionService) Protocol() v1.Protocol                   { return s.protocol }
+func (s selectionService) InternalPolicyLocal() bool               { return s.local }
+func (s selectionService) ExternallyAccessible() bool              { return false }
+func (s selectionService) ExternalIPs() []net.IP                   { return nil }
+func (s selectionService) LoadBalancerVIPs() []net.IP              { return nil }
+func (s selectionService) SessionAffinityType() v1.ServiceAffinity { return v1.ServiceAffinityNone }
+func TestUDPInstalledProjectionCommittedReadbackAndPoolChoice(t *testing.T) {
+	j, _ := memoryJournal()
+	p := &Proxier{nodeIP: net.ParseIP("172.30.55.2")}
+	svc := selectionService{udpProjectionService: udpProjectionService{frontend: netip.MustParseAddrPort("10.96.0.20:80")}, protocol: v1.ProtocolUDP}
+	cluster := udpProjectionEndpoints([]netip.AddrPort{netip.MustParseAddrPort("10.244.1.8:8080"), netip.MustParseAddrPort("10.244.1.9:9090")})
+	// Largest equal-size pool uses lowest port, matching policyPool. The second
+	// ready endpoint is not actually in the generated redirect and is ineligible.
+	fixture := selectionPolicy("a", "10.244.1.8:8080")
+	fixture.LocalBackends = nil
+	fixture.Revision.Rules = udpProjectedRules(fixture)
+	observed := ""
+	load := func(rules string) error { observed = rules; return nil }
+	read := func() (string, error) { return observed, nil }
+	if err := j.apply(fixture.Anchor, "uid1", fixture.Revision.Rules, read, load); err != nil {
+		t.Fatal(err)
+	}
+	capture := func() (udpInstalledPolicy, error) {
+		return captureUDPInstalledPolicy(j, fixture.Anchor, "uid1", p, svc, cluster, nil, fixture.LocalPodCIDR, observed)
+	}
+	snapshot, err := capture()
+	if err != nil {
+		t.Fatal(err)
+	}
+	if len(snapshot.Backends) != 1 || snapshot.Backends[0].Port() != 8080 {
+		t.Fatal("wrong effective pool")
+	}
+	r := j.data.Anchors[fixture.Anchor]
+	r.Pending = r.Active
+	if _, err = capture(); err == nil {
+		t.Fatal("pending intent treated as successful installation")
+	}
+	r.Pending = -1
+	observed += "foreign rule\n"
+	if _, err = capture(); err == nil {
+		t.Fatal("foreign readback accepted")
+	}
+	observed = strings.TrimSuffix(observed, "foreign rule\n")
+	j.blocked = true
+	if _, err = capture(); err == nil {
+		t.Fatal("uncertain persistence accepted")
+	}
+	j.blocked = false
+	svc.local = true
+	if _, err = capture(); err == nil {
+		t.Fatal("Local policy accepted")
+	}
+	svc.local = false
+	svc.protocol = v1.ProtocolTCP
+	if _, err = capture(); err == nil {
+		t.Fatal("TCP accepted")
+	}
+}
+
+func TestUDPInstalledProjectionRejectsUnsupportedMetadata(t *testing.T) {
+	for _, mutate := range []func(*udpInstalledPolicy){
+		func(p *udpInstalledPolicy) { p.Fingerprint = strings.Repeat("z", 64) },
+		func(p *udpInstalledPolicy) { p.Frontend = netip.MustParseAddrPort("[fd00::20]:80") },
+		func(p *udpInstalledPolicy) { p.Backends[0] = netip.MustParseAddrPort("10.244.2.8:8080") },
+		func(p *udpInstalledPolicy) { p.Backends = append(p.Backends, p.Backends[0]) },
+		func(p *udpInstalledPolicy) {
+			p.Backends = append(p.Backends, netip.MustParseAddrPort("10.244.1.9:9090"))
+		},
+		func(p *udpInstalledPolicy) { p.LocalPodCIDR = netip.MustParsePrefix("0.0.0.0/0") },
+		func(p *udpInstalledPolicy) { p.NodeIP = netip.MustParseAddr("10.244.1.1") },
+	} {
+		p := selectionPolicy("a", "10.244.1.8:8080")
+		mutate(&p)
+		if err := validateUDPInstalledPolicy(p); err == nil {
+			t.Fatal("unsupported metadata accepted")
+		}
+	}
+}
+
+func TestUDPSelectorDeletedServiceLifecycle(t *testing.T) {
+	old := selectionPolicy("a", "10.244.1.8:8080")
+	empty := selectionPolicy("b")
+	absent, err := newUDPAbsentPolicy(old.Boot, old.Anchor, udpRevision{UID: old.Revision.UID, Token: "k8s-udp-" + strings.Repeat("c", 32), Rules: canonicalUDPRules("")}, ruleFingerprint(""))
+	if err != nil {
+		t.Fatal(err)
+	}
+	recreated := selectionPolicy("d", "10.244.1.8:8080")
+	recreated.Revision.UID = "uid2"
+	withdrawn := selectionPolicy("e", "10.244.1.9:8080")
+	withdrawn.Revision.UID = "uid2"
+	for _, tc := range []struct {
+		name             string
+		current, retired udpInstalledPolicy
+		kind             string
+		noRules          bool
+	}{
+		{"empty-is-service", empty, old, "conditional-owner-check", false},
+		{"deleted", absent, old, "conditional-owner-check", true},
+		{"recreated-eligible", recreated, old, "preserve", false},
+		{"recreated-withdrawn", withdrawn, old, "conditional-owner-check", false},
+		{"absent-never-owned-translation", recreated, absent, "preserve", false},
+	} {
+		t.Run(tc.name, func(t *testing.T) {
+			selector, err := newUDPSelectionPolicy(tc.current, tc.retired)
+			if err != nil {
+				t.Fatal(err)
+			}
+			got := selector.selectState(selectionState(), 2)
+			if got.Kind != tc.kind || got.NoRules != tc.noRules {
+				t.Fatalf("unexpected selection %+v", got)
+			}
+			if got.Kind == "conditional-owner-check" {
+				if got.RetiredToken != old.Revision.Token {
+					t.Fatal("old owner lost")
+				}
+				if tc.noRules && got.CurrentToken != "" {
+					t.Fatal("NO_RULES cannot use tombstone token as a PF label")
+				}
+				if !tc.noRules && got.CurrentToken != tc.current.Revision.Token {
+					t.Fatal("current fence lost")
+				}
+			}
+		})
+	}
+	selector, err := newUDPSelectionPolicy(absent, old)
+	if err != nil {
+		t.Fatal(err)
+	}
+	foreign := selectionState()
+	foreign.Wire.Address[0] = netip.MustParseAddrPort("10.245.1.4:41000")
+	foreign.Stack.Address[0] = foreign.Wire.Address[0]
+	if got := selector.selectState(foreign, 2); got.Kind != "preserve" {
+		t.Fatalf("deleted policy broadened former source class: %+v", got)
+	}
+	if empty.Revision.Rules == absent.Revision.Rules {
+		t.Fatal("empty Service and absent anchor collapsed")
+	}
+}
+
+func TestUDPAbsentProjectionRejectsAmbiguity(t *testing.T) {
+	old := selectionPolicy("a")
+	absent, err := newUDPAbsentPolicy(old.Boot, old.Anchor, udpRevision{UID: "uid1", Token: old.Revision.Token, Rules: canonicalUDPRules("")}, ruleFingerprint(""))
+	if err != nil {
+		t.Fatal(err)
+	}
+	for _, change := range []func(*udpInstalledPolicy){
+		func(p *udpInstalledPolicy) { p.Frontend = old.Frontend },
+		func(p *udpInstalledPolicy) { p.LocalPodCIDR = old.LocalPodCIDR },
+		func(p *udpInstalledPolicy) { p.NodeIP = old.NodeIP },
+		func(p *udpInstalledPolicy) { p.Backends = []netip.AddrPort{netip.MustParseAddrPort("10.244.1.8:8080")} },
+		func(p *udpInstalledPolicy) { p.Revision.Rules = old.Revision.Rules },
+		func(p *udpInstalledPolicy) { p.Kind = "unknown" },
+	} {
+		invalid := cloneUDPInstalledPolicy(absent)
+		change(&invalid)
+		if validateUDPInstalledPolicy(invalid) == nil {
+			t.Fatal("accepted ambiguous absent policy")
+		}
+	}
+}
+
+func TestUDPProspectiveProjectionBindsAllocatedRevision(t *testing.T) {
+	expected := selectionPolicy("a", "10.244.1.8:8080")
+	renderer := &Proxier{nodeIP: net.IP(expected.NodeIP.AsSlice())}
+	svc := selectionService{udpProjectionService: udpProjectionService{frontend: expected.Frontend}, protocol: v1.ProtocolUDP}
+	pool := udpProjectionEndpoints(expected.Backends)
+	projection, err := projectUDPInstalledPolicy(expected.Boot, expected.Anchor, expected.Revision, renderer, svc, pool, pool, expected.LocalPodCIDR, strings.Repeat("0", 64))
+	if err != nil {
+		t.Fatal(err)
+	}
+	if projection.Revision != expected.Revision || projection.Fingerprint != strings.Repeat("0", 64) {
+		t.Fatal("prospective identity changed")
+	}
+	bad := expected.Revision
+	bad.Rules = canonicalUDPRules("")
+	if _, err := projectUDPInstalledPolicy(expected.Boot, expected.Anchor, bad, renderer, svc, pool, pool, expected.LocalPodCIDR, strings.Repeat("0", 64)); err == nil {
+		t.Fatal("prospective metadata did not bind allocated rules")
+	}
+}
