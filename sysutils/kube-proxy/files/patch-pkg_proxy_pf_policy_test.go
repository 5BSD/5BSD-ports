--- pkg/proxy/pf/policy_test.go.orig
+++ pkg/proxy/pf/policy_test.go
@@ -0,0 +1,216 @@
+package pf
+
+import (
+	"k8s.io/kubernetes/pkg/proxy"
+	proxyutil "k8s.io/kubernetes/pkg/proxy/util"
+	"net"
+	"strings"
+	"testing"
+)
+
+type policyService struct {
+	proxy.ServicePort
+	internal, external bool
+}
+
+func (s policyService) InternalPolicyLocal() bool { return s.internal }
+func (s policyService) ExternalPolicyLocal() bool { return s.external }
+func (s policyService) ClusterIP() net.IP         { return net.ParseIP("10.96.0.20") }
+func (s policyService) Port() int                 { return 80 }
+func (s policyService) NodePort() int             { return 30080 }
+
+type policyEndpoint struct {
+	proxy.Endpoint
+	ip   string
+	port int
+}
+
+func (e policyEndpoint) IP() string { return e.ip }
+func (e policyEndpoint) Port() int  { return e.port }
+func TestPolicyRules(t *testing.T) {
+	remote := policyEndpoint{ip: "10.244.0.9", port: 8080}
+	local := policyEndpoint{ip: "10.244.1.9", port: 8080}
+	for _, internal := range []bool{false, true} {
+		for _, external := range []bool{false, true} {
+			for _, hasLocal := range []bool{false, true} {
+				name := "cluster"
+				if internal {
+					name += "-internal-local"
+				}
+				if external {
+					name += "-external-local"
+				}
+				if hasLocal {
+					name += "-has-local"
+				}
+				t.Run(name, func(t *testing.T) {
+					p := &Proxier{pfData: proxyutil.NewLineBuffer(), nodeIP: net.ParseIP("172.30.55.2"), localDetector: NewDetectLocalByCIDR("10.244.0.0/16")}
+					cluster := []proxy.Endpoint{remote}
+					var locals []proxy.Endpoint
+					if hasLocal {
+						cluster = append(cluster, local)
+						locals = []proxy.Endpoint{local}
+					}
+					p.writePolicyRules("inet", "tcp", policyService{internal: internal, external: external}, []net.IP{p.nodeIP, net.ParseIP("127.0.0.1")}, cluster, locals)
+					rules := strings.Split(p.pfData.String(), "\n")
+					var internalRule, externalRule, podRule string
+					for _, line := range rules {
+						if strings.Contains(line, " in ") && strings.Contains(line, "to 10.96.0.20 port 80") {
+							internalRule = line
+						}
+						if strings.Contains(line, " in ") && strings.Contains(line, "to 172.30.55.2 port 30080") {
+							if strings.Contains(line, "from any ") || strings.Contains(line, "from ! ") {
+								externalRule = line
+							} else {
+								podRule = line
+							}
+						}
+						if strings.Contains(line, "to 127.0.0.1") {
+							t.Fatal("loopback NodePort emitted")
+						}
+					}
+					check := func(rule string, localPolicy bool) {
+						t.Helper()
+						if rule == "" {
+							t.Fatal("missing policy rule")
+						}
+						if localPolicy && !hasLocal {
+							if !strings.HasPrefix(rule, "block drop in quick ") {
+								t.Fatalf("missing no-local drop: %s", rule)
+							}
+							return
+						}
+						if !strings.HasPrefix(rule, "match in ") {
+							t.Fatalf("missing redirect: %s", rule)
+						}
+						if strings.Contains(rule, "10.244.0.9") == localPolicy {
+							t.Fatalf("incorrect remote endpoint selection: %s", rule)
+						}
+						if hasLocal && !strings.Contains(rule, "10.244.1.9") {
+							t.Fatalf("missing local endpoint: %s", rule)
+						}
+					}
+					check(internalRule, internal)
+					check(externalRule, external)
+					if external && (!strings.Contains(podRule, "from <local_sources>") || !strings.Contains(podRule, "10.244.0.9")) {
+						t.Fatalf("missing Pod/node cluster shortcut: %s", podRule)
+					}
+				})
+			}
+		}
+	}
+}
+func TestPolicyPoolDeterministic(t *testing.T) {
+	endpoints := []proxy.Endpoint{policyEndpoint{ip: "10.0.0.2", port: 9090}, policyEndpoint{ip: "10.0.0.1", port: 8080}}
+	for i := 0; i < 20; i++ {
+		_, hosts, port := policyPool(endpoints)
+		if port != 8080 || hosts != "{ 10.0.0.1 }" {
+			t.Fatalf("unstable tie: %s:%d", hosts, port)
+		}
+	}
+}
+
+func TestHostSourcePolicies(t *testing.T) {
+	for _, internal := range []bool{false, true} {
+		for _, external := range []bool{false, true} {
+			for _, hasLocal := range []bool{false, true} {
+				p := &Proxier{pfData: proxyutil.NewLineBuffer(), nodeIP: net.ParseIP("172.30.55.2"), localDetector: NewDetectLocalByCIDR("10.244.0.0/16")}
+				cluster := []proxy.Endpoint{policyEndpoint{ip: "10.244.0.9", port: 8080}}
+				var local []proxy.Endpoint
+				if hasLocal {
+					local = []proxy.Endpoint{policyEndpoint{ip: "10.244.1.9", port: 8080}}
+					cluster = append(cluster, local...)
+				}
+				p.writePolicyRules("inet", "udp", policyService{internal: internal, external: external}, []net.IP{p.nodeIP}, cluster, local)
+				var service, node string
+				for _, line := range strings.Split(p.pfData.String(), "\n") {
+					if !strings.Contains(line, "from self to") {
+						continue
+					}
+					if !strings.HasPrefix(line, "match out inet proto udp ") || !strings.HasSuffix(line, "nat-to 172.30.55.2") {
+						t.Fatalf("invalid host translation: %s", line)
+					}
+					if strings.Contains(line, "to 10.96.0.20 port 80") {
+						if service != "" {
+							t.Fatal("duplicate host service policy")
+						}
+						service = line
+					}
+					if strings.Contains(line, "to 172.30.55.2 port 30080") {
+						if node != "" {
+							t.Fatal("external policy overrides host shortcut")
+						}
+						node = line
+					}
+				}
+				if internal && !hasLocal {
+					if service != "" {
+						t.Fatal("host service bypasses internal Local policy with no local endpoints")
+					}
+				} else {
+					if service == "" || strings.Contains(service, "10.244.0.9") == internal {
+						t.Fatalf("incorrect host service policy: %s", service)
+					}
+					if hasLocal && !strings.Contains(service, "10.244.1.9") {
+						t.Fatal("local endpoint missing")
+					}
+				}
+				if node == "" || !strings.Contains(node, "10.244.0.9") {
+					t.Fatalf("host NodePort must use cluster endpoints: %s", node)
+				}
+			}
+		}
+	}
+}
+
+func TestHostSourceIPv6AndEmptyPool(t *testing.T) {
+	p := &Proxier{pfData: proxyutil.NewLineBuffer(), nodeIP: net.ParseIP("fd00::2")}
+	p.policyRedirect("inet6", "tcp", "any", net.ParseIP("fd01::10"), 443, []proxy.Endpoint{policyEndpoint{ip: "fd02::3", port: 8443}}, true, "")
+	rules := p.pfData.String()
+	if !strings.HasPrefix(rules, "match out inet6 proto tcp from self to fd01::10 port 443") || !strings.Contains(rules, "nat-to fd00::2") {
+		t.Fatalf("invalid IPv6 host rule: %s", rules)
+	}
+	p.pfData.Reset()
+	p.policyRedirect("inet6", "tcp", "any", net.ParseIP("fd01::10"), 443, nil, true, "")
+	if strings.Contains(p.pfData.String(), "nat-to") || strings.Count(p.pfData.String(), "block drop") != 2 {
+		t.Fatal("empty pool must block without translation")
+	}
+}
+
+func TestNodePortClusterSNAT(t *testing.T) {
+	for _, proto := range []string{"tcp", "udp"} {
+		for _, externalLocal := range []bool{false, true} {
+			p := &Proxier{pfData: proxyutil.NewLineBuffer(), nodeIP: net.ParseIP("172.30.55.2"), localDetector: NewDetectLocalByCIDR("10.244.0.0/16")}
+			ep := []proxy.Endpoint{policyEndpoint{ip: "10.244.0.9", port: 8080}}
+			p.writePolicyRules("inet", proto, policyService{external: externalLocal}, []net.IP{p.nodeIP}, ep, ep)
+			tag := "kube-np-inet-" + proto + "-30080"
+			tagged := 0
+			for _, line := range strings.Split(p.pfData.String(), "\n") {
+				if strings.Contains(line, " tag ") {
+					tagged++
+					if externalLocal || !strings.HasPrefix(line, "match in inet proto "+proto+" from any to 172.30.55.2 port 30080 ") || !strings.HasSuffix(line, "tag "+tag) {
+						t.Fatalf("incorrect SNAT classification: %s", line)
+					}
+				}
+			}
+			output := "match out inet proto " + proto + " tagged " + tag + " nat-to 172.30.55.2"
+			if externalLocal {
+				if strings.Contains(p.pfData.String(), "tagged ") || tagged != 0 {
+					t.Fatal("Local policy must preserve external source addresses")
+				}
+			} else if tagged != 1 || !strings.Contains(p.pfData.String(), output) {
+				t.Fatal("Cluster NodePort missing scoped output SNAT")
+			}
+		}
+	}
+	p := &Proxier{pfData: proxyutil.NewLineBuffer(), nodeIP: net.ParseIP("fd00::2")}
+	p.policyRedirect("inet6", "udp", "any", net.ParseIP("fd00::2"), 30080, []proxy.Endpoint{policyEndpoint{ip: "fd02::3", port: 8080}}, true, "kube-np-inet6-udp-30080")
+	if !strings.Contains(p.pfData.String(), "match out inet6 proto udp tagged kube-np-inet6-udp-30080 nat-to fd00::2") {
+		t.Fatal("missing IPv6 scoped SNAT")
+	}
+	p.pfData.Reset()
+	p.policyRedirect("inet6", "udp", "any", net.ParseIP("fd00::2"), 30080, nil, true, "kube-np-inet6-udp-30080")
+	if strings.Contains(p.pfData.String(), "nat-to") || strings.Contains(p.pfData.String(), " tag ") {
+		t.Fatal("empty endpoint pool must not translate")
+	}
+}
