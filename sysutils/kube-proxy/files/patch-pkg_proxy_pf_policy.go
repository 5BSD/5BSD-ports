--- pkg/proxy/pf/policy.go.orig
+++ pkg/proxy/pf/policy.go
@@ -0,0 +1,165 @@
+package pf
+
+import (
+	"crypto/sha256"
+	"encoding/hex"
+	"fmt"
+	utilexec "k8s.io/utils/exec"
+	"net"
+	"sort"
+	"strconv"
+	"strings"
+
+	"k8s.io/kubernetes/pkg/proxy"
+)
+
+const pfRuleGenerationMarker = "__FIVEBSD_PF_RULE_GENERATION__"
+
+// labelPFRuleGeneration gives every redirect match in one service anchor a
+// stable semantic generation ID. Unchanged rules retain their label across
+// syncs; a policy or endpoint change produces a new label. Include the anchor
+// in the digest so distinct service anchors cannot accidentally share owners.
+func labelPFRuleGeneration(anchor, rules string) string {
+	if !strings.Contains(rules, pfRuleGenerationMarker) {
+		return rules
+	}
+	canonical := strings.ReplaceAll(rules, pfRuleGenerationMarker, "")
+	digest := sha256.Sum256([]byte(anchor + "\x00" + canonical))
+	label := "k8s-" + hex.EncodeToString(digest[:12])
+	return strings.ReplaceAll(rules, pfRuleGenerationMarker, label)
+}
+
+// PF currently uses one target port per pool. Preserve that limitation, but
+// never combine endpoints belonging to different traffic policies. Stable ties
+// avoid selecting a different pool on otherwise identical reconciliations.
+func policyPool(endpoints []proxy.Endpoint) ([]proxy.Endpoint, string, int) {
+	groups := map[int][]proxy.Endpoint{}
+	for _, ep := range endpoints {
+		groups[ep.Port()] = append(groups[ep.Port()], ep)
+	}
+	ports := make([]int, 0, len(groups))
+	for port := range groups {
+		ports = append(ports, port)
+	}
+	sort.Ints(ports)
+	var selected []proxy.Endpoint
+	port := 0
+	for _, candidate := range ports {
+		if len(groups[candidate]) > len(selected) {
+			selected, port = groups[candidate], candidate
+		}
+	}
+	hosts := make([]string, 0, len(selected))
+	for _, ep := range selected {
+		hosts = append(hosts, ep.IP())
+	}
+	sort.Strings(hosts)
+	return selected, "{ " + strings.Join(hosts, ", ") + " }", port
+}
+
+func (p *Proxier) policyRedirect(af, proto, source string, destination net.IP, port int, endpoints []proxy.Endpoint, nodeOrigin bool, snatTag, generation string) {
+	selected, hosts, targetPort := policyPool(endpoints)
+	// Source selection precedes outbound destination translation. A multi-homed
+	// node may otherwise send a service request using an unroutable interface
+	// address. Translate node-owned sources to the configured cluster node IP.
+	// Keep this before generic redirects and out of external-only policy pools.
+	if nodeOrigin && len(selected) > 0 {
+		p.pfData.Write("match out", af, "proto", proto,
+			"from self to", destination.String(), "port", strconv.Itoa(port),
+			"rdr-to", hosts, "port", strconv.Itoa(targetPort), "round-robin",
+			"nat-to", p.nodeIP.String(), "label", generation)
+	}
+	for _, direction := range []string{"in", "out"} {
+		if len(selected) == 0 {
+			p.pfData.Write("block drop", direction, "quick", af, "proto", proto,
+				"from", source, "to", destination.String(), "port", strconv.Itoa(port))
+		} else {
+			rule := []interface{}{"match", direction, af, "proto", proto,
+				"from", source, "to", destination.String(), "port", strconv.Itoa(port),
+				"rdr-to", hosts, "port", strconv.Itoa(targetPort), "round-robin"}
+			if direction == "in" && snatTag != "" {
+				rule = append(rule, "tag", snatTag)
+			}
+			rule = append(rule, "label", generation)
+			p.pfData.Write(rule...)
+		}
+	}
+	// Forwarded external Cluster traffic needs an output-side NAT state so
+	// replies traverse this node. Tag only the incoming NodePort redirect;
+	// matching endpoint addresses alone would also NAT direct pod traffic.
+	if snatTag != "" && len(selected) > 0 {
+		p.pfData.Write("match out", af, "proto", proto, "tagged", snatTag,
+			"nat-to", p.nodeIP.String())
+	}
+}
+
+func (p *Proxier) writePolicyRules(af, proto string, svc proxy.ServicePort, nodeIPs []net.IP, cluster, local []proxy.Endpoint) {
+	internal := cluster
+	if svc.InternalPolicyLocal() {
+		internal = local
+	}
+	p.policyRedirect(af, proto, "any", svc.ClusterIP(), svc.Port(), internal, true, "", pfRuleGenerationMarker)
+	if svc.NodePort() != 0 {
+		// Kubernetes short-circuits Pod- and node-originated traffic to cluster
+		// endpoints even with external Local policy. Keep source classes disjoint.
+		sources := []string{}
+		if p.localDetector != nil && p.localDetector.IsImplemented() {
+			sources = append(sources, p.localDetector.IfLocal())
+		}
+		for _, ip := range nodeIPs {
+			if !ip.IsLoopback() {
+				sources = append(sources, ip.String())
+			}
+		}
+		sourceSet := "<local_sources>"
+		if svc.ExternalPolicyLocal() && len(sources) > 0 {
+			p.pfData.Write("table", sourceSet, "const", "{ "+strings.Join(sources, ", ")+" }")
+		}
+		for _, ip := range nodeIPs {
+			if ip.IsLoopback() {
+				continue
+			}
+			if !svc.ExternalPolicyLocal() {
+				p.policyRedirect(af, proto, "any", ip, svc.NodePort(), cluster, true, fmt.Sprintf("kube-np-%s-%s-%d", af, proto, svc.NodePort()), pfRuleGenerationMarker)
+				continue
+			}
+			externalSource := "any"
+			if len(sources) > 0 {
+				p.policyRedirect(af, proto, sourceSet, ip, svc.NodePort(), cluster, true, "", pfRuleGenerationMarker)
+				externalSource = "! " + sourceSet
+			}
+			p.policyRedirect(af, proto, externalSource, ip, svc.NodePort(), local, false, "", pfRuleGenerationMarker)
+		}
+	}
+	// Reflection needs source translation after redirecting back to the sender.
+	// Deduplicate endpoints that are eligible for both policies.
+	seen := map[string]bool{}
+	for _, pool := range [][]proxy.Endpoint{cluster, local} {
+		selected, _, port := policyPool(pool)
+		for _, ep := range selected {
+			key := net.JoinHostPort(ep.IP(), strconv.Itoa(port))
+			if seen[key] {
+				continue
+			}
+			seen[key] = true
+			p.pfData.Write("match out", af, "proto", proto, "from", ep.IP(), "to", ep.IP(),
+				"port", strconv.Itoa(port), "nat-to", p.nodeIP.String())
+		}
+	}
+}
+
+// Tables loaded with an anchor can outlive its filter rules. Clear tables first
+// so any active references are released when the old rules are removed.
+func clearServiceTables(exec utilexec.Interface, anchor string) error {
+	out, err := exec.Command("pfctl", "-a", anchor, "-F", "Tables").CombinedOutput()
+	if err != nil && strings.TrimSpace(string(out)) != "pfctl: Anchor does not exist" {
+		return fmt.Errorf("clear policy tables for %s: %w: %s", anchor, err, out)
+	}
+	return nil
+}
+func clearServiceAnchor(exec utilexec.Interface, anchor string) error {
+	if err := clearServiceTables(exec, anchor); err != nil {
+		return err
+	}
+	return exec.Command("pfctl", "-a", anchor, "-F", "rules").Run()
+}
