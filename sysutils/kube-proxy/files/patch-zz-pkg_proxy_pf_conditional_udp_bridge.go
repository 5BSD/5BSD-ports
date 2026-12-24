--- pkg/proxy/pf/policy.go.orig
+++ pkg/proxy/pf/policy.go
@@ -71,8 +71,12 @@
 	}
 	for _, direction := range []string{"in", "out"} {
 		if len(selected) == 0 {
-			p.pfData.Write("block drop", direction, "quick", af, "proto", proto,
-				"from", source, "to", destination.String(), "port", strconv.Itoa(port))
+			rule := []interface{}{"block", "drop", direction, "quick", af, "proto", proto,
+				"from", source, "to", destination.String(), "port", strconv.Itoa(port)}
+			if generation != "" {
+				rule = append(rule, "label", generation)
+			}
+			p.pfData.Write(rule...)
 		} else {
 			rule := []interface{}{"match", direction, af, "proto", proto,
 				"from", source, "to", destination.String(), "port", strconv.Itoa(port),
--- pkg/proxy/pf/policy_test.go.orig
+++ pkg/proxy/pf/policy_test.go
@@ -242,8 +242,13 @@
 			} else if generation != label {
 				t.Fatalf("one service anchor used multiple generations: %s vs %s", generation, label)
 			}
+		} else if strings.HasPrefix(line, "block drop ") {
+			fields := strings.Fields(line)
+			if len(fields) < 2 || fields[len(fields)-2] != "label" || fields[len(fields)-1] != generation {
+				t.Fatalf("block rule must carry the anchor generation: %s", line)
+			}
 		} else if strings.Contains(line, " label ") {
-			t.Fatalf("non-RDR rule was labeled: %s", line)
+			t.Fatalf("unexpected non-service rule label: %s", line)
 		}
 	}
 	if rdrCount < 2 {
@@ -266,8 +271,8 @@
 	if !strings.Contains(empty, "block drop") {
 		t.Fatalf("empty endpoint policy did not emit blocking rules: %s", empty)
 	}
-	if strings.Contains(empty, " label ") {
-		t.Fatalf("block-only policy received a redirect generation label: %s", empty)
+	if count := strings.Count(empty, " label k8s-"); count < 2 {
+		t.Fatalf("block-only anchor must carry its generation on every blocking rule: %s", empty)
 	}
 	p.pfData.Reset()
 	p.redirectRule("inet", "tcp", net.ParseIP("10.96.0.30"), 443, "{ 10.244.1.20 }", 8443)
--- pkg/proxy/pf/proxier.go.orig
+++ pkg/proxy/pf/proxier.go
@@ -103,8 +103,12 @@
 	// Successful serving view only; failed inventory/deletion retains old view
 	// so the normal sync retry rescans. No state IDs persist across syncs.
 
-	udpInventory func(context.Context) (udpPlanInventory, error)
-	udpRemove    func(context.Context, []udpExistingStateID) (int, error)
+	udpInventory          func(context.Context) (udpPlanInventory, error)
+	udpRemove             func(context.Context, []udpExistingStateID) (int, error)
+	udpConditionalRemove  func(context.Context, []udpPFAnchorCleanup) (udpPFTransactionResult, error)
+	udpJournal            *udpGenerationJournal
+	udpJournalPath        string
+	udpConditionalEnabled bool
 
 	// Address family for this proxier
 	ipFamily v1.IPFamily
@@ -173,8 +177,10 @@
 	nodePortAddressStrings []string,
 	nodePodCIDRs ...string,
 ) (*Proxier, error) {
-	if os.Getenv("FIVEBSD_PF_JOURNAL_DIR") != "" || os.Getenv("FIVEBSD_PF_UDP_CLEANUP") != "" {
-		return nil, fmt.Errorf("retired experimental UDP journal/conditional settings unsupported; remove before using standard userspace cleanup")
+	conditionalUDP := os.Getenv("FIVEBSD_PF_UDP_CLEANUP") == "1"
+	journalDir := os.Getenv("FIVEBSD_PF_JOURNAL_DIR")
+	if journalDir == "" {
+		journalDir = "/var/db/kube-proxy"
 	}
 	logger := klog.LoggerWithValues(klog.FromContext(ctx), "ipFamily", ipFamily)
 	nodePortAddresses := proxyutil.NewNodePortAddresses(ipFamily, nodePortAddressStrings)
@@ -186,6 +192,7 @@
 	}
 	proxier := &Proxier{
 		udpInventory: nativeUDPInventory, udpRemove: removeUDPExistingStates,
+		udpConditionalRemove: removeUDPConditionalPlans, udpJournalPath: journalDir + "/pf-generations.json", udpConditionalEnabled: conditionalUDP,
 		ipFamily:            ipFamily,
 		svcPortMap:          make(proxy.ServicePortMap),
 		serviceChanges:      proxy.NewServiceChangeTracker(ipFamily, newServiceInfoWrapper, nil),
@@ -505,6 +512,20 @@
 	}
 
 	sort.Slice(nodeIPs, func(i, j int) bool { return nodeIPs[i].String() < nodeIPs[j].String() })
+	if proxier.udpConditionalEnabled && proxier.udpJournal == nil {
+		journal, err := openUDPGenerationJournal(proxier.udpJournalPath)
+		if err != nil {
+			proxier.pendingStaleAnchors = staleAnchors
+			return fmt.Errorf("open PF generation journal: %w", err)
+		}
+		proxier.udpJournal = journal
+	}
+	if proxier.udpConditionalEnabled {
+		if err := rememberUDPServiceFrontends(proxier.udpJournal, proxier.svcPortMap, nodeIPs); err != nil {
+			proxier.pendingStaleAnchors = staleAnchors
+			return fmt.Errorf("persist UDP frontend ownership: %w", err)
+		}
+	}
 
 	// Build rules for each service-port.
 	for svcName, svc := range proxier.svcPortMap {
@@ -548,7 +569,19 @@
 			}
 			klog.Infof("EOF")
 		}
-		input := []byte(labelPFRuleGeneration("cni-rdr/"+svcInfo.anchorName, proxier.pfData.String()))
+		rawRules := proxier.pfData.String()
+		var labeledRules string
+		if proxier.udpConditionalEnabled {
+			var labelErr error
+			labeledRules, _, labelErr = proxier.udpJournal.labelRules("cni-rdr/"+svcInfo.anchorName, rawRules)
+			if labelErr != nil {
+				syncErrors = append(syncErrors, fmt.Errorf("journal PF generation for %s: %w", svcInfo.anchorName, labelErr))
+				continue
+			}
+		} else {
+			labeledRules = labelPFRuleGeneration("cni-rdr/"+svcInfo.anchorName, rawRules)
+		}
+		input := []byte(labeledRules)
 		cmd := proxier.exec.Command("pfctl", "-a", "cni-rdr/"+svcInfo.anchorName, "-f", "-")
 		cmd.SetStdin(bytes.NewReader(input))
 		output, err := cmd.CombinedOutput()
@@ -569,6 +602,13 @@
 	proxier.pendingStaleAnchors = sets.NewString()
 	for _, a := range staleAnchors.List() {
 		proxier.logger.V(2).Info("deleting PF anchor", a)
+		if proxier.udpConditionalEnabled {
+			if _, _, err := proxier.udpJournal.prepare("cni-rdr/"+a, ""); err != nil {
+				proxier.pendingStaleAnchors.Insert(a)
+				syncErrors = append(syncErrors, fmt.Errorf("journal deleted PF anchor %s: %w", a, err))
+				continue
+			}
+		}
 		if err := clearServiceAnchor(proxier.exec, "cni-rdr/"+a); err != nil {
 			proxier.pendingStaleAnchors.Insert(a)
 			syncErrors = append(syncErrors, fmt.Errorf("delete service anchor %s: %w", a, err))
@@ -583,7 +623,17 @@
 				proxier.logger.Info("UDP cleanup does not cover scoped or non-unicast IPv6 NodePort frontends", "count", unsupportedNodeIPs)
 			}
 			ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
-			result, err := cleanupUDPClusterIPs(ctx, serving, proxier.udpInventory, proxier.udpRemove)
+			var result udpExistingCleanupResult
+			if proxier.udpConditionalEnabled {
+				anchors, anchorErr := udpServiceAnchors(proxier.svcPortMap, nodeIPs)
+				if anchorErr != nil {
+					err = anchorErr
+				} else {
+					result, err = cleanupUDPConditionalPlans(ctx, serving, anchors, proxier.udpInventory, proxier.udpJournal, proxier.udpConditionalRemove)
+				}
+			} else {
+				result, err = cleanupUDPClusterIPs(ctx, serving, proxier.udpInventory, proxier.udpRemove)
+			}
 			cancel()
 			if err != nil {
 				syncErrors = append(syncErrors, fmt.Errorf("cleanup stale UDP states: %w", err))
--- /dev/null
+++ pkg/proxy/pf/udp_conditional_bridge.go
@@ -0,0 +1,76 @@
+package pf
+
+import (
+	"fmt"
+	"strings"
+)
+
+// udpConditionalIdentity is the complete compare-and-delete identity accepted
+// by 5BSD's DIOCUDPSTATECOND. Addresses and ports stay in host-order Go form;
+// the native boundary encodes them exactly once to the PF wire ABI.
+type udpConditionalIdentity struct {
+	ID                        uint64
+	Creator                   uint32
+	Protocol, Direction       uint8
+	Interface                 string
+	Wire, Stack               udpObservedKey
+	Anchor, Owner, Generation string
+	Ticket                    uint32
+}
+
+type udpConditionalResult uint32
+
+const (
+	udpCondDeleted  udpConditionalResult = 1
+	udpCondAbsent   udpConditionalResult = 2
+	udpCondMismatch udpConditionalResult = 3
+	udpCondStale    udpConditionalResult = 4
+	udpCondMatch    udpConditionalResult = 5
+)
+
+// validateConditionalIdentity rejects incomplete/ambiguous owner evidence
+// before crossing the ioctl boundary. Empty anchors use NO_RULES only in the
+// native implementation and therefore carry no ticket/generation.
+func validateConditionalIdentity(id udpConditionalIdentity, noRules bool) error {
+	if id.ID == 0 || id.Creator == 0 || id.Protocol != 17 || (id.Direction != 1 && id.Direction != 2) {
+		return fmt.Errorf("invalid UDP state identity")
+	}
+	if id.Interface == "" || len(id.Interface) >= 16 || strings.IndexByte(id.Interface, 0) >= 0 {
+		return fmt.Errorf("invalid PF interface identity")
+	}
+	for _, key := range []udpObservedKey{id.Wire, id.Stack} {
+		for _, ap := range key.Address {
+			if !ap.IsValid() || ap.Port() == 0 || !ap.Addr().IsValid() {
+				return fmt.Errorf("incomplete PF tuple identity")
+			}
+		}
+	}
+	if id.Anchor == "" || len(id.Anchor) >= 1024 || strings.Contains(id.Anchor, "..") || strings.IndexByte(id.Anchor, 0) >= 0 {
+		return fmt.Errorf("invalid PF anchor")
+	}
+	if !validUDPLabel(id.Owner) || id.Owner == "" {
+		return fmt.Errorf("invalid PF owner label")
+	}
+	if noRules {
+		if id.Generation != "" || id.Ticket != 0 {
+			return fmt.Errorf("invalid empty-anchor PF identity")
+		}
+	} else if !validUDPLabel(id.Generation) || id.Generation == "" || id.Owner == id.Generation || id.Ticket == 0 {
+		return fmt.Errorf("invalid active PF owner/generation/ticket")
+	}
+	if id.Wire.RoutingDomain != id.Stack.RoutingDomain {
+		return fmt.Errorf("routing-domain mismatch")
+	}
+	return nil
+}
+
+// makeConditionalIdentity binds selected inventory state to retained PF rule
+// ownership supplied by the anchor inventory. It never constructs a partial
+// tuple or guesses ownership from the service frontend alone.
+func makeConditionalIdentity(s udpObservedState, anchor, owner, generation string, ticket uint32, noRules bool) (udpConditionalIdentity, error) {
+	id := udpConditionalIdentity{ID: s.ID, Creator: s.Creator, Protocol: s.Protocol, Direction: s.Direction, Interface: s.Interface, Wire: s.Wire, Stack: s.Stack, Anchor: anchor, Owner: owner, Generation: generation, Ticket: ticket}
+	if err := validateConditionalIdentity(id, noRules); err != nil {
+		return udpConditionalIdentity{}, err
+	}
+	return id, nil
+}
--- /dev/null
+++ pkg/proxy/pf/udp_conditional_bridge_test.go
@@ -0,0 +1,47 @@
+package pf
+
+import (
+	"net/netip"
+	"testing"
+)
+
+func validBridgeState() udpObservedState {
+	k := udpObservedKey{Address: [2]netip.AddrPort{netip.MustParseAddrPort("192.0.2.1:443"), netip.MustParseAddrPort("198.51.100.2:53000")}}
+	return udpObservedState{ID: 12, Creator: 7, Protocol: 17, Direction: 1, Interface: "em0", Wire: k, Stack: k}
+}
+func TestConditionalIdentityValidatesCompleteKernelCompareKey(t *testing.T) {
+	s := validBridgeState()
+	id, err := makeConditionalIdentity(s, "kubernetes/service/ns/name", "k8s-cccccccccccccccccccccccc", "k8s-aaaaaaaaaaaaaaaaaaaaaaaa", 9, false)
+	if err != nil {
+		t.Fatal(err)
+	}
+	cases := []struct {
+		name   string
+		mutate func(*udpConditionalIdentity)
+	}{{"id", func(x *udpConditionalIdentity) { x.ID = 0 }}, {"creator", func(x *udpConditionalIdentity) { x.Creator = 0 }}, {"protocol", func(x *udpConditionalIdentity) { x.Protocol = 6 }}, {"direction", func(x *udpConditionalIdentity) { x.Direction = 0 }}, {"interface", func(x *udpConditionalIdentity) { x.Interface = "" }}, {"wire tuple", func(x *udpConditionalIdentity) { x.Wire.Address[0] = netip.AddrPort{} }}, {"stack tuple", func(x *udpConditionalIdentity) { x.Stack.Address[1] = netip.AddrPort{} }}, {"owner", func(x *udpConditionalIdentity) { x.Owner = "" }}, {"generation", func(x *udpConditionalIdentity) { x.Generation = x.Owner }}, {"ticket", func(x *udpConditionalIdentity) { x.Ticket = 0 }}}
+	for _, tc := range cases {
+		t.Run(tc.name, func(t *testing.T) {
+			x := id
+			tc.mutate(&x)
+			if validateConditionalIdentity(x, false) == nil {
+				t.Fatal("accepted incomplete/invalid compare key")
+			}
+		})
+	}
+}
+func TestConditionalIdentityEmptyAnchorUsesNoRulesShape(t *testing.T) {
+	s := validBridgeState()
+	id, err := makeConditionalIdentity(s, "kubernetes/service/ns/name", "k8s-cccccccccccccccccccccccc", "", 0, true)
+	if err != nil {
+		t.Fatal(err)
+	}
+	id.Generation = "k8s-aaaaaaaaaaaaaaaaaaaaaaaa"
+	if validateConditionalIdentity(id, true) == nil {
+		t.Fatal("accepted generation in NO_RULES request")
+	}
+	id.Generation = ""
+	id.Ticket = 7
+	if validateConditionalIdentity(id, true) == nil {
+		t.Fatal("accepted ticket in NO_RULES request")
+	}
+}
--- /dev/null
+++ pkg/proxy/pf/udp_conditional_freebsd.go
@@ -0,0 +1,226 @@
+//go:build freebsd && cgo
+
+package pf
+
+/*
+#include <sys/types.h>
+#include <sys/ioctl.h>
+#include <sys/stat.h>
+#include <sys/socket.h>
+#include <sys/tree.h>
+#include <net/if.h>
+#include <netinet/in.h>
+#include <net/pfvar.h>
+#include <errno.h>
+#include <fcntl.h>
+#include <stdint.h>
+#include <stddef.h>
+#include <string.h>
+#include <stdlib.h>
+#include <unistd.h>
+
+_Static_assert(sizeof(struct pf_udp_cond_key)==16,"conditional key ABI");
+_Static_assert(sizeof(struct pfioc_udp_cond)==1248,"conditional request ABI");
+_Static_assert(offsetof(struct pfioc_udp_cond,key)==32,"conditional key offset");
+_Static_assert(offsetof(struct pfioc_udp_cond,anchor)==80,"conditional anchor offset");
+_Static_assert(offsetof(struct pfioc_udp_cond,owner)==1104,"conditional owner offset");
+_Static_assert(offsetof(struct pfioc_udp_cond,generation)==1168,"conditional generation offset");
+_Static_assert(IOCPARM_LEN(DIOCUDPSTATECOND)==sizeof(struct pfioc_udp_cond),"conditional ioctl encoding");
+_Static_assert(IOCGROUP(DIOCUDPSTATECOND)=='D' && (DIOCUDPSTATECOND&0xff)==240,"conditional ioctl identity");
+_Static_assert(PF_UDP_COND_VERSION==1,"conditional version ABI");
+_Static_assert(PF_UDP_COND_DRYRUN==0x01 && PF_UDP_COND_NO_RULES==0x02,"conditional flags ABI");
+_Static_assert(PF_UDP_COND_DELETED==1 && PF_UDP_COND_ABSENT==2 &&
+ PF_UDP_COND_MISMATCH==3 && PF_UDP_COND_STALE==4 && PF_UDP_COND_MATCH==5,
+ "conditional result ABI");
+
+static int udp_cond_open(int *fd) {
+ struct stat st;
+ *fd=open("/dev/pf",O_RDWR|O_CLOEXEC|O_NOFOLLOW);
+ if(*fd<0)return errno;
+ if(fstat(*fd,&st)<0){int e=errno;close(*fd);*fd=-1;return e;}
+ if(!S_ISCHR(st.st_mode)){close(*fd);*fd=-1;return ENODEV;}
+ return 0;
+}
+static int udp_cond_rules(int fd,const char *anchor,uint32_t *ticket,uint32_t *count) {
+ struct pfioc_rule q;memset(&q,0,sizeof(q));
+ if(strlcpy(q.anchor,anchor,sizeof(q.anchor))>=sizeof(q.anchor))return ENAMETOOLONG;
+ if(ioctl(fd,DIOCGETRULES,&q)<0)return errno;
+ *ticket=q.ticket;*count=q.nr;return 0;
+}
+static int udp_cond_rule_label(int fd,const char *anchor,uint32_t ticket,uint32_t nr,char *label,size_t n) {
+ struct pfioc_rule q;memset(&q,0,sizeof(q));q.ticket=ticket;q.nr=nr;
+ if(strlcpy(q.anchor,anchor,sizeof(q.anchor))>=sizeof(q.anchor))return ENAMETOOLONG;
+ if(ioctl(fd,DIOCGETRULE,&q)<0)return errno;
+ if(strnlen(q.rule.label,sizeof(q.rule.label))==sizeof(q.rule.label))return EPROTO;
+ if(strlcpy(label,q.rule.label,n)>=n)return EOVERFLOW;
+ return 0;
+}
+static int udp_cond_end(int fd,uint32_t ticket){if(ioctl(fd,DIOCXEND,&ticket)<0)return errno;return 0;}
+static int udp_cond_delete(int fd,const uint8_t id[8],const uint8_t creator[4],
+ const uint8_t *address,const uint8_t *port,const uint16_t *rdomain,
+ uint8_t direction,const char *ifname,const char *anchor,const char *owner,
+ const char *generation,int no_rules,uint32_t ticket,uint32_t *result) {
+ struct pfioc_udp_cond q;memset(&q,0,sizeof(q));memcpy(&q.id,id,8);memcpy(&q.creatorid,creator,4);
+ q.version=PF_UDP_COND_VERSION;q.flags=no_rules?PF_UDP_COND_NO_RULES:0;q.ticket=ticket;
+ q.proto=IPPROTO_UDP;q.direction=direction;
+ for(int k=0;k<2;k++){q.key[k].af=AF_INET;q.key[k].rdomain=rdomain[k];memcpy(q.key[k].addr,address+k*8,8);memcpy(q.key[k].port,port+k*4,4);}
+ if(strlcpy(q.ifname,ifname,sizeof(q.ifname))>=sizeof(q.ifname) ||
+    strlcpy(q.anchor,anchor,sizeof(q.anchor))>=sizeof(q.anchor) ||
+    strlcpy(q.owner,owner,sizeof(q.owner))>=sizeof(q.owner) ||
+    strlcpy(q.generation,generation,sizeof(q.generation))>=sizeof(q.generation))return ENAMETOOLONG;
+ if(ioctl(fd,DIOCUDPSTATECOND,&q)<0)return errno;*result=q.result;return 0;
+}
+static int udp_cond_close(int fd){if(close(fd)<0)return errno;return 0;}
+*/
+import "C"
+
+import (
+	"context"
+	"errors"
+	"encoding/binary"
+	"fmt"
+	"syscall"
+	"unsafe"
+)
+
+type nativeUDPConditionalSession struct{ fd C.int }
+type nativeUDPConditionalOpener struct{}
+
+func removeUDPConditionalPlans(ctx context.Context, plans []udpPFAnchorCleanup) (udpPFTransactionResult, error) {
+	return runUDPConditionalTransaction(ctx, nativeUDPConditionalOpener{}, plans)
+}
+
+func (nativeUDPConditionalOpener) Open(ctx context.Context) (udpPFConditionalSession, error) {
+	if err := ctx.Err(); err != nil {
+		return nil, err
+	}
+	var fd C.int
+	if e := syscall.Errno(C.udp_cond_open(&fd)); e != 0 {
+		return nil, e
+	}
+	return &nativeUDPConditionalSession{fd: fd}, nil
+}
+func missingUDPAnchorError(err error) bool {
+	return errors.Is(err, syscall.EINVAL)
+}
+
+func (s *nativeUDPConditionalSession) GetRules(ctx context.Context, anchor string) (udpPFRuleSnapshot, error) {
+	if err := ctx.Err(); err != nil {
+		return udpPFRuleSnapshot{}, err
+	}
+	ca := C.CString(anchor)
+	defer C.free(unsafe.Pointer(ca))
+	var ticket, count C.uint32_t
+	if e := C.udp_cond_rules(s.fd, ca, &ticket, &count); e != 0 {
+		errno := syscall.Errno(e)
+		if missingUDPAnchorError(errno) {
+			// PF returns EINVAL from DIOCGETRULES for an anchor ruleset that
+			// no longer exists. Treat that as an empty snapshot so the
+			// conditional ioctl can use NO_RULES and verify stale state.
+			return udpPFRuleSnapshot{}, nil
+		}
+		return udpPFRuleSnapshot{}, errno
+	}
+	if count > 4096 {
+		_ = C.udp_cond_end(s.fd, ticket)
+		return udpPFRuleSnapshot{}, fmt.Errorf("PF anchor rule count exceeds bound")
+	}
+	out := udpPFRuleSnapshot{Ticket: uint32(ticket), Labels: make([]string, 0, int(count))}
+	for i := uint32(0); i < uint32(count); i++ {
+		if err := ctx.Err(); err != nil {
+			_ = C.udp_cond_end(s.fd, ticket)
+			return udpPFRuleSnapshot{}, err
+		}
+		var buf [64]C.char
+		if e := C.udp_cond_rule_label(s.fd, ca, ticket, C.uint32_t(i), &buf[0], C.size_t(len(buf))); e != 0 {
+			_ = C.udp_cond_end(s.fd, ticket)
+			return udpPFRuleSnapshot{}, syscall.Errno(e)
+		}
+		out.Labels = append(out.Labels, C.GoString(&buf[0]))
+	}
+	if count == 0 {
+		if e := C.udp_cond_end(s.fd, ticket); e != 0 {
+			return udpPFRuleSnapshot{}, syscall.Errno(e)
+		}
+		out.Ticket = 0
+	}
+	return out, nil
+}
+func (s *nativeUDPConditionalSession) DeleteConditional(ctx context.Context, id udpConditionalIdentity, noRules bool) (udpConditionalResult, error) {
+	if err := ctx.Err(); err != nil {
+		return 0, err
+	}
+	if err := validateConditionalIdentity(id, noRules); err != nil {
+		return 0, err
+	}
+	if !id.Wire.Address[0].Addr().Is4() || !id.Wire.Address[1].Addr().Is4() || !id.Stack.Address[0].Addr().Is4() || !id.Stack.Address[1].Addr().Is4() {
+		return 0, fmt.Errorf("K1 conditional cleanup supports IPv4 only")
+	}
+	var rawID [8]byte
+	binary.BigEndian.PutUint64(rawID[:], id.ID)
+	var creator [4]byte
+	binary.BigEndian.PutUint32(creator[:], id.Creator)
+	var addresses [2][2][4]C.uint8_t
+	var ports [2][2][2]C.uint8_t
+	var domains [2]C.uint16_t
+	keys := []udpObservedKey{id.Wire, id.Stack}
+	for k, key := range keys {
+		domains[k] = C.uint16_t(key.RoutingDomain)
+		for n, ap := range key.Address {
+			a := ap.Addr().As4()
+			p := ap.Port()
+			for b := 0; b < 4; b++ {
+				addresses[k][n][b] = C.uint8_t(a[b])
+			}
+			ports[k][n][0] = C.uint8_t(p >> 8)
+			ports[k][n][1] = C.uint8_t(p)
+		}
+	}
+	var generation string
+	if !noRules {
+		generation = id.Generation
+	}
+	ca := C.CString(id.Anchor)
+	co := C.CString(id.Owner)
+	cg := C.CString(generation)
+	ci := C.CString(id.Interface)
+	defer C.free(unsafe.Pointer(ca))
+	defer C.free(unsafe.Pointer(co))
+	defer C.free(unsafe.Pointer(cg))
+	defer C.free(unsafe.Pointer(ci))
+	var result C.uint32_t
+	ad := (*C.uint8_t)(unsafe.Pointer(&addresses[0][0][0]))
+	pd := (*C.uint8_t)(unsafe.Pointer(&ports[0][0]))
+	dd := &domains[0]
+	e := C.udp_cond_delete(s.fd, (*C.uint8_t)(unsafe.Pointer(&rawID[0])), (*C.uint8_t)(unsafe.Pointer(&creator[0])), ad, pd, dd, C.uint8_t(id.Direction), ci, ca, co, cg, C.int(boolInt(noRules)), C.uint32_t(id.Ticket), &result)
+	if e != 0 {
+		return 0, syscall.Errno(e)
+	}
+	return udpConditionalResult(result), nil
+}
+func boolInt(v bool) int {
+	if v {
+		return 1
+	}
+	return 0
+}
+func (s *nativeUDPConditionalSession) End(_ context.Context, ticket uint32) error {
+	if ticket == 0 {
+		return fmt.Errorf("refuse to release zero PF ticket")
+	}
+	if e := C.udp_cond_end(s.fd, C.uint32_t(ticket)); e != 0 {
+		return syscall.Errno(e)
+	}
+	return nil
+}
+func (s *nativeUDPConditionalSession) Close() error {
+	if s.fd < 0 {
+		return nil
+	}
+	fd := s.fd
+	s.fd = -1
+	if e := C.udp_cond_close(fd); e != 0 {
+		return syscall.Errno(e)
+	}
+	return nil
+}
--- /dev/null
+++ pkg/proxy/pf/udp_conditional_integration_test.go
@@ -0,0 +1,134 @@
+package pf
+
+import (
+	"context"
+	"net"
+	"net/netip"
+	"path/filepath"
+	"testing"
+
+	v1 "k8s.io/api/core/v1"
+)
+
+func TestConditionalCleanupReconcileUsesDurableOwnerAndExactAnchor(t *testing.T) {
+	t.Setenv("FIVEBSD_PF_UDP_CLEANUP", "1")
+	t.Setenv("FIVEBSD_PF_JOURNAL_DIR", t.TempDir())
+	p, _, _ := newUDPTestProxier(t)
+	svc := udpTestService()
+	ep := udpTestSlice()
+	p.OnServiceAdd(svc)
+	p.OnEndpointSliceAdd(ep)
+	// Prepare the prior durable generation that owns the stale connection.
+	p.svcPortMap.Update(p.serviceChanges)
+	anchor := udpServiceAnchor(p, v1.ProtocolUDP)
+	journal, err := openUDPGenerationJournal(filepath.Join(t.TempDir(), "journal", "generations.json"))
+	if err != nil {
+		t.Fatal(err)
+	}
+	p.udpJournal = journal
+	oldOwner, _, err := p.udpJournal.prepare(anchor, "prior-policy-fingerprint")
+	if err != nil {
+		t.Fatal(err)
+	}
+	stateKey := udpObservedKey{Address: [2]netip.AddrPort{
+		netip.MustParseAddrPort("10.244.0.5:45000"), netip.MustParseAddrPort("10.96.0.20:53"),
+	}}
+	state := udpObservedState{ID: 101, Creator: 42, Protocol: 17, Direction: 1, Interface: "em0", Wire: stateKey, Stack: udpObservedKey{Address: [2]netip.AddrPort{
+		netip.MustParseAddrPort("10.244.0.5:45000"), netip.MustParseAddrPort("10.244.1.8:5353"),
+	}}}
+	p.udpInventory = func(context.Context) (udpPlanInventory, error) {
+		return udpPlanInventory{States: []udpObservedState{state}, Complete: true, LocalCreator: 42}, nil
+	}
+	called := 0
+	p.udpConditionalRemove = func(_ context.Context, plans []udpPFAnchorCleanup) (udpPFTransactionResult, error) {
+		called++
+		if len(plans) != 1 || plans[0].Anchor != anchor || len(plans[0].States) != 1 || plans[0].States[0].ID != state.ID {
+			t.Fatalf("unexpected conditional plan: %+v", plans)
+		}
+		if len(plans[0].RetiredOwners) != 1 || plans[0].RetiredOwners[0] != oldOwner {
+			t.Fatalf("prior generation not retained: %+v", plans[0].RetiredOwners)
+		}
+		return udpPFTransactionResult{Deleted: 1}, nil
+	}
+	if err := p.syncProxyRules(); err != nil {
+		t.Fatal(err)
+	}
+	if called != 1 {
+		t.Fatalf("conditional cleanup calls=%d; stale state was not planned", called)
+	}
+	if err := p.udpJournal.close(); err != nil {
+		t.Fatal(err)
+	}
+	p.udpJournal = nil
+}
+
+func TestUDPServingIncludesEmptyCurrentService(t *testing.T) {
+	p, _, _ := newUDPTestProxier(t)
+	p.OnServiceAdd(udpTestService())
+	p.svcPortMap.Update(p.serviceChanges)
+	serving, _, err := udpServingClusterIPs(p.svcPortMap, nil, []net.IP{net.ParseIP("172.30.55.2")})
+	if err != nil {
+		t.Fatal(err)
+	}
+	frontend := netip.MustParseAddrPort("10.96.0.20:53")
+	backends, found := serving[frontend]
+	if !found || len(backends) != 0 {
+		t.Fatalf("empty service frontend not retained for cleanup: found=%v backends=%v", found, backends)
+	}
+}
+
+func TestDeletedServiceHistoricalFrontendUsesNoRulesAndRetiredOwner(t *testing.T) {
+	path := filepath.Join(t.TempDir(), "journal", "generations.json")
+	anchor := "cni-rdr/kube-svc-v4-old-service"
+	frontend := netip.MustParseAddrPort("10.96.0.44:53")
+	j, err := openUDPGenerationJournal(path)
+	if err != nil {
+		t.Fatal(err)
+	}
+	owner, _, err := j.prepare(anchor, "old-rules")
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err := j.rememberFrontends(anchor, []netip.AddrPort{frontend}); err != nil {
+		t.Fatal(err)
+	}
+	if _, retired, err := j.prepare(anchor, ""); err != nil || len(retired) != 1 || retired[0] != owner {
+		t.Fatalf("deletion did not retire prior owner: %v %v", retired, err)
+	}
+	if err := j.close(); err != nil {
+		t.Fatal(err)
+	}
+	// A new process sees only the durable journal and no current service map.
+	j, err = openUDPGenerationJournal(path)
+	if err != nil {
+		t.Fatal(err)
+	}
+	defer j.close()
+	wire := udpObservedKey{Address: [2]netip.AddrPort{netip.MustParseAddrPort("10.244.0.5:40000"), frontend}}
+	stack := udpObservedKey{Address: [2]netip.AddrPort{netip.MustParseAddrPort("10.244.0.5:40000"), netip.MustParseAddrPort("10.244.0.8:5353")}}
+	state := udpObservedState{ID: 123, Creator: 42, Protocol: 17, Direction: 1, Interface: "em0", Wire: wire, Stack: stack}
+	session := &fakeConditionalSession{
+		snapshots: []udpPFRuleSnapshot{{Ticket: 0, Labels: nil}},
+		outcomes:  []udpConditionalResult{udpCondDeleted},
+	}
+	result, err := cleanupUDPConditionalPlans(context.Background(), map[netip.AddrPort]map[netip.AddrPort]bool{}, map[netip.AddrPort]string{},
+		func(context.Context) (udpPlanInventory, error) {
+			return udpPlanInventory{States: []udpObservedState{state}, Complete: true, LocalCreator: 42}, nil
+		},
+		j, func(ctx context.Context, plans []udpPFAnchorCleanup) (udpPFTransactionResult, error) {
+			if len(plans) != 1 || plans[0].Anchor != anchor || len(plans[0].States) != 1 || len(plans[0].RetiredOwners) != 1 || plans[0].RetiredOwners[0] != owner {
+				t.Fatalf("historical deleted-Service plan incorrect: %+v", plans)
+			}
+			return runUDPConditionalTransaction(ctx, fakeConditionalOpener{session}, plans)
+		})
+	if err != nil {
+		t.Fatal(err)
+	}
+	if result.Selected != 1 || result.Deleted != 1 || len(session.calls) != 1 {
+		t.Fatalf("result=%+v calls=%d", result, len(session.calls))
+	}
+	got := session.calls[0]
+	if got.Anchor != anchor || got.Owner != owner || got.Generation != "" || got.Ticket != 0 || len(session.noRulesCalls) != 1 || !session.noRulesCalls[0] {
+		t.Fatalf("deleted Service did not use exact NO_RULES identity: %+v noRules=%v", got, session.noRulesCalls)
+	}
+}
--- /dev/null
+++ pkg/proxy/pf/udp_conditional_transaction.go
@@ -0,0 +1,150 @@
+package pf
+
+import (
+	"context"
+	"fmt"
+	"sort"
+	"strings"
+)
+
+type udpPFRuleSnapshot struct {
+	Ticket uint32
+	Labels []string
+}
+
+// udpPFConditionalSession binds every method to one open /dev/pf fd. GetRules
+// creates a descriptor-owned GETRULE transaction; End releases that ticket.
+type udpPFConditionalSession interface {
+	GetRules(context.Context, string) (udpPFRuleSnapshot, error)
+	DeleteConditional(context.Context, udpConditionalIdentity, bool) (udpConditionalResult, error)
+	End(context.Context, uint32) error
+	Close() error
+}
+type udpPFConditionalOpener interface {
+	Open(context.Context) (udpPFConditionalSession, error)
+}
+type udpPFAnchorCleanup struct {
+	Anchor        string
+	States        []udpObservedState
+	RetiredOwners []string
+}
+type udpPFTransactionResult struct{ Deleted, Absent, Mismatched, Stale int }
+
+func runUDPConditionalTransaction(ctx context.Context, opener udpPFConditionalOpener, plans []udpPFAnchorCleanup) (result udpPFTransactionResult, err error) {
+	if ctx == nil || opener == nil {
+		return result, fmt.Errorf("missing PF conditional transaction dependency")
+	}
+	session, e := opener.Open(ctx)
+	if e != nil {
+		return result, e
+	}
+	defer func() {
+		if ce := session.Close(); err == nil && ce != nil {
+			err = ce
+		}
+	}()
+	for _, plan := range plans {
+		e = runUDPAnchorTransaction(ctx, session, plan, &result)
+		if e != nil {
+			return result, e
+		}
+	}
+	return result, nil
+}
+func runUDPAnchorTransaction(ctx context.Context, session udpPFConditionalSession, plan udpPFAnchorCleanup, result *udpPFTransactionResult) (err error) {
+	if err = ctx.Err(); err != nil {
+		return err
+	}
+	snap, err := session.GetRules(ctx, plan.Anchor)
+	if err != nil {
+		return err
+	}
+	if snap.Ticket != 0 {
+		defer func() {
+			if e := session.End(ctx, snap.Ticket); e != nil {
+				if err == nil {
+					err = fmt.Errorf("release PF rules ticket: %w", e)
+				} else {
+					err = fmt.Errorf("%v; release PF rules ticket: %w", err, e)
+				}
+			}
+		}()
+	}
+	noRules := len(snap.Labels) == 0
+	generation := ""
+	if noRules {
+		if snap.Ticket != 0 {
+			return fmt.Errorf("empty PF anchor returned a rules ticket")
+		}
+	} else {
+		if snap.Ticket == 0 {
+			return fmt.Errorf("active PF anchor missing rules ticket")
+		}
+		gens := map[string]bool{}
+		for _, label := range snap.Labels {
+			if strings.HasPrefix(label, "k8s-") {
+				gens[label] = true
+			}
+		}
+		if len(gens) != 1 {
+			return fmt.Errorf("PF anchor has ambiguous active generation labels")
+		}
+		for g := range gens {
+			generation = g
+		}
+	}
+	owners := uniqueSortedLabels(plan.RetiredOwners)
+	if len(plan.States) > 0 && len(owners) == 0 {
+		return fmt.Errorf("no retained PF owner labels for stale states")
+	}
+	for _, state := range plan.States {
+		matched := false
+		for _, owner := range owners {
+			ticket := snap.Ticket
+			if noRules {
+				ticket = 0
+			}
+			id, e := makeConditionalIdentity(state, plan.Anchor, owner, generation, ticket, noRules)
+			if e != nil {
+				return e
+			}
+			outcome, e := session.DeleteConditional(ctx, id, noRules)
+			if e != nil {
+				return e
+			}
+			switch outcome {
+			case udpCondDeleted:
+				result.Deleted++
+				matched = true
+			case udpCondAbsent:
+				result.Absent++
+				matched = true
+			case udpCondMismatch:
+				result.Mismatched++
+			case udpCondStale:
+				result.Stale++
+			default:
+				return fmt.Errorf("unexpected DIOCUDPSTATECOND result %d", outcome)
+			}
+			if matched {
+				break
+			}
+		}
+		if !matched {
+			return fmt.Errorf("no retained owner matched stale UDP state %016x/%08x", state.ID, state.Creator)
+		}
+	}
+	return nil
+}
+func uniqueSortedLabels(labels []string) []string {
+	seen := map[string]bool{}
+	out := make([]string, 0, len(labels))
+	for _, s := range labels {
+		if validUDPLabel(s) && !seen[s] {
+			seen[s] = true
+			out = append(out, s)
+		}
+	}
+	sort.Strings(out)
+	return out
+}
--- /dev/null
+++ pkg/proxy/pf/udp_conditional_transaction_test.go
@@ -0,0 +1,98 @@
+package pf
+
+import (
+	"context"
+	"errors"
+	"net/netip"
+	"reflect"
+	"syscall"
+	"testing"
+)
+
+func TestMissingUDPAnchorRecognizesOnlyDIOCGetRulesEINVAL(t *testing.T) {
+	for _, tc := range []struct {
+		err  error
+		want bool
+	}{{syscall.EINVAL, true}, {syscall.ENOENT, false}, {syscall.EPERM, false}} {
+		if got := missingUDPAnchorError(tc.err); got != tc.want {
+			t.Errorf("missingUDPAnchorError(%v)=%v, want %v", tc.err, got, tc.want)
+		}
+	}
+}
+
+type fakeConditionalOpener struct{ session *fakeConditionalSession }
+
+func (f fakeConditionalOpener) Open(context.Context) (udpPFConditionalSession, error) {
+	f.session.log = append(f.session.log, "open")
+	return f.session, nil
+}
+
+type fakeConditionalSession struct {
+	log              []string
+	snapshots        []udpPFRuleSnapshot
+	outcomes         []udpConditionalResult
+	calls            []udpConditionalIdentity
+	noRulesCalls     []bool
+	endErr, closeErr error
+}
+
+func (f *fakeConditionalSession) GetRules(_ context.Context, a string) (udpPFRuleSnapshot, error) {
+	f.log = append(f.log, "rules:"+a)
+	x := f.snapshots[0]
+	f.snapshots = f.snapshots[1:]
+	return x, nil
+}
+func (f *fakeConditionalSession) DeleteConditional(_ context.Context, id udpConditionalIdentity, noRules bool) (udpConditionalResult, error) {
+	f.calls = append(f.calls, id)
+	f.noRulesCalls = append(f.noRulesCalls, noRules)
+	f.log = append(f.log, "delete:"+id.Anchor+":"+id.Owner)
+	x := f.outcomes[0]
+	f.outcomes = f.outcomes[1:]
+	return x, nil
+}
+func (f *fakeConditionalSession) End(_ context.Context, t uint32) error {
+	f.log = append(f.log, "end")
+	if t == 0 {
+		return errors.New("zero ticket")
+	}
+	return f.endErr
+}
+func (f *fakeConditionalSession) Close() error { f.log = append(f.log, "close"); return f.closeErr }
+func txnState(id uint64) udpObservedState {
+	k := udpObservedKey{Address: [2]netip.AddrPort{netip.MustParseAddrPort("192.0.2.1:443"), netip.MustParseAddrPort("198.51.100.2:53")}}
+	return udpObservedState{ID: id, Creator: 8, Protocol: 17, Direction: 1, Interface: "em0", Wire: k, Stack: k}
+}
+func TestUDPConditionalTransactionAEmptyBAndSameFDTicket(t *testing.T) {
+	s := &fakeConditionalSession{snapshots: []udpPFRuleSnapshot{{Ticket: 71, Labels: []string{"k8s-aaaaaaaaaaaaaaaaaaaaaaaa"}}, {Ticket: 0, Labels: nil}, {Ticket: 72, Labels: []string{"k8s-bbbbbbbbbbbbbbbbbbbbbbbb"}}}, outcomes: []udpConditionalResult{udpCondDeleted, udpCondDeleted, udpCondMismatch, udpCondDeleted}}
+	plans := []udpPFAnchorCleanup{{Anchor: "kubernetes/service/ns/svc", States: []udpObservedState{txnState(1)}, RetiredOwners: []string{"k8s-cccccccccccccccccccccccc"}}, {Anchor: "kubernetes/service/ns/svc", States: []udpObservedState{txnState(2)}, RetiredOwners: []string{"k8s-cccccccccccccccccccccccc"}}, {Anchor: "kubernetes/service/ns/svc", States: []udpObservedState{txnState(3)}, RetiredOwners: []string{"k8s-cccccccccccccccccccccccc", "k8s-dddddddddddddddddddddddd"}}}
+	r, err := runUDPConditionalTransaction(context.Background(), fakeConditionalOpener{s}, plans)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if r.Deleted != 3 || r.Mismatched != 1 || len(s.calls) != 4 {
+		t.Fatalf("result=%+v calls=%d", r, len(s.calls))
+	}
+	if s.calls[0].Ticket != 71 || s.calls[1].Ticket != 0 || s.calls[1].Generation != "" || s.calls[2].Owner != "k8s-cccccccccccccccccccccccc" || s.calls[3].Owner != "k8s-dddddddddddddddddddddddd" || s.calls[3].Ticket != 72 || s.calls[3].Generation != "k8s-bbbbbbbbbbbbbbbbbbbbbbbb" {
+		t.Fatalf("bad A→empty→B identities: %+v", s.calls)
+	}
+	want := []string{"open", "rules:kubernetes/service/ns/svc", "delete:kubernetes/service/ns/svc:k8s-cccccccccccccccccccccccc", "end", "rules:kubernetes/service/ns/svc", "delete:kubernetes/service/ns/svc:k8s-cccccccccccccccccccccccc", "rules:kubernetes/service/ns/svc", "delete:kubernetes/service/ns/svc:k8s-cccccccccccccccccccccccc", "delete:kubernetes/service/ns/svc:k8s-dddddddddddddddddddddddd", "end", "close"}
+	if !reflect.DeepEqual(s.log, want) {
+		t.Fatalf("operation order/single-session violation\n got %v\nwant %v", s.log, want)
+	}
+}
+func TestUDPConditionalTransactionRejectsAmbiguousGenerationAndReleases(t *testing.T) {
+	s := &fakeConditionalSession{snapshots: []udpPFRuleSnapshot{{Ticket: 1, Labels: []string{"k8s-a", "k8s-b"}}}}
+	if _, err := runUDPConditionalTransaction(context.Background(), fakeConditionalOpener{s}, []udpPFAnchorCleanup{{Anchor: "a", States: []udpObservedState{txnState(1)}, RetiredOwners: []string{"k8s-eeeeeeeeeeeeeeeeeeeeeeee"}}}); err == nil {
+		t.Fatal("accepted ambiguous active generation")
+	}
+	if len(s.calls) != 0 || s.log[len(s.log)-1] != "close" {
+		t.Fatalf("attempted unsafe ioctl or leaked fd: %v", s.log)
+	}
+}
+func TestUDPConditionalTransactionPropagatesTicketReleaseError(t *testing.T) {
+	s := &fakeConditionalSession{snapshots: []udpPFRuleSnapshot{{Ticket: 3, Labels: []string{"k8s-ffffffffffffffffffffffff"}}}, outcomes: []udpConditionalResult{udpCondDeleted}, endErr: errors.New("release")}
+	_, err := runUDPConditionalTransaction(context.Background(), fakeConditionalOpener{s}, []udpPFAnchorCleanup{{Anchor: "a", States: []udpObservedState{txnState(1)}, RetiredOwners: []string{"k8s-eeeeeeeeeeeeeeeeeeeeeeee"}}})
+	if err == nil {
+		t.Fatal("suppressed ticket release error")
+	}
+}
--- /dev/null
+++ pkg/proxy/pf/udp_conditional_unsupported.go
@@ -0,0 +1,15 @@
+//go:build !freebsd || !cgo
+
+package pf
+
+import (
+	"context"
+	"fmt"
+)
+
+func removeUDPConditionalPlans(ctx context.Context, _ []udpPFAnchorCleanup) (udpPFTransactionResult, error) {
+	if err := ctx.Err(); err != nil {
+		return udpPFTransactionResult{}, err
+	}
+	return udpPFTransactionResult{}, fmt.Errorf("PF conditional UDP cleanup requires the 5BSD cgo DIOCUDPSTATECOND ABI")
+}
--- /dev/null
+++ pkg/proxy/pf/udp_generation_journal.go
@@ -0,0 +1,414 @@
+package pf
+
+import (
+	"crypto/rand"
+	"crypto/sha256"
+	"encoding/hex"
+	"encoding/json"
+	"fmt"
+	"io"
+	"net/netip"
+	"os"
+	"path/filepath"
+	"sort"
+	"strings"
+	"sync"
+	"syscall"
+)
+
+// udpGenerationJournal is an append-only ownership ledger. State IDs are
+// deliberately absent: only durable rule labels survive restart. Callers
+// persist a changed/empty anchor before loading or removing its PF rules.
+type udpGenerationJournal struct {
+	mu       sync.Mutex
+	path     string
+	entries  map[string]udpGenerationEntry
+	lockFile *os.File
+	dirty    bool
+}
+
+// labelRules assigns a durable random generation to the exact canonical PF
+// rules. The journal is advanced before the caller loads rules, so a crash can
+// leave an extra retired owner but cannot forget an owner from an old rule.
+func (j *udpGenerationJournal) labelRules(anchor, rules string) (string, []string, error) {
+	if !strings.Contains(rules, pfRuleGenerationMarker) {
+		return rules, nil, nil
+	}
+	canonical := strings.ReplaceAll(rules, pfRuleGenerationMarker, "")
+	fingerprint := fmt.Sprintf("%x", sha256.Sum256([]byte(canonical)))
+	generation, retired, err := j.prepare(anchor, fingerprint)
+	if err != nil {
+		return "", nil, err
+	}
+	return strings.ReplaceAll(rules, pfRuleGenerationMarker, generation), retired, nil
+}
+
+func (j *udpGenerationJournal) retiredOwners(anchor string) ([]string, error) {
+	if j == nil || !validUDPJournalAnchor(anchor) {
+		return nil, fmt.Errorf("invalid PF anchor or journal")
+	}
+	j.mu.Lock()
+	defer j.mu.Unlock()
+	if j.dirty {
+		if err := j.saveLocked(); err != nil {
+			return nil, err
+		}
+	}
+	return append([]string(nil), j.entries[anchor].Retired...), nil
+}
+
+// rememberFrontends retains historical Service keys so a deleted Service's
+// already-expired PF anchor can still be checked under NO_RULES. Entries only
+// grow; a reused frontend remains protected by owner/generation matching.
+func (j *udpGenerationJournal) rememberFrontends(anchor string, frontends []netip.AddrPort) error {
+	if j == nil || !validUDPJournalAnchor(anchor) {
+		return fmt.Errorf("invalid PF anchor or journal")
+	}
+	j.mu.Lock()
+	defer j.mu.Unlock()
+	e := j.entries[anchor]
+	seen := make(map[string]bool, len(e.Frontends))
+	changed := false
+	for _, raw := range e.Frontends {
+		seen[raw] = true
+	}
+	for _, frontend := range frontends {
+		if !frontend.IsValid() || frontend.Port() == 0 {
+			return fmt.Errorf("invalid UDP frontend for PF journal")
+		}
+		raw := frontend.String()
+		if !seen[raw] {
+			e.Frontends = append(e.Frontends, raw)
+			seen[raw] = true
+			changed = true
+		}
+	}
+	if len(e.Frontends) > 4096 {
+		return fmt.Errorf("PF journal frontend history exceeds bound")
+	}
+	if !changed {
+		return nil
+	}
+	j.entries[anchor] = e
+	j.dirty = true
+	return j.saveLocked()
+}
+
+func (j *udpGenerationJournal) historicalFrontends() (map[netip.AddrPort]string, error) {
+	if j == nil {
+		return nil, fmt.Errorf("missing PF generation journal")
+	}
+	j.mu.Lock()
+	defer j.mu.Unlock()
+	if j.dirty {
+		if err := j.saveLocked(); err != nil {
+			return nil, err
+		}
+	}
+	out := make(map[netip.AddrPort]string)
+	for anchor, entry := range j.entries {
+		for _, raw := range entry.Frontends {
+			frontend, err := netip.ParseAddrPort(raw)
+			if err != nil || !frontend.IsValid() || frontend.Port() == 0 {
+				return nil, fmt.Errorf("invalid historical frontend in PF journal")
+			}
+			if prior, exists := out[frontend]; exists && prior != anchor {
+				return nil, fmt.Errorf("historical UDP frontend has ambiguous PF anchors")
+			}
+			out[frontend] = anchor
+		}
+	}
+	return out, nil
+}
+
+type udpGenerationEntry struct {
+	Fingerprint string   `json:"fingerprint"`
+	Active      string   `json:"active,omitempty"`
+	Retired     []string `json:"retired,omitempty"`
+	Frontends   []string `json:"frontends,omitempty"`
+}
+type udpGenerationJournalFile struct {
+	Version int                           `json:"version"`
+	Anchors map[string]udpGenerationEntry `json:"anchors"`
+}
+
+func openUDPGenerationJournal(path string) (*udpGenerationJournal, error) {
+	if path == "" || !filepath.IsAbs(path) {
+		return nil, fmt.Errorf("PF generation journal path must be absolute")
+	}
+	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
+		return nil, err
+	}
+	dirInfo, err := os.Lstat(filepath.Dir(path))
+	if err != nil || !dirInfo.IsDir() {
+		return nil, fmt.Errorf("PF generation journal parent is not a directory")
+	}
+	if err := os.Chmod(filepath.Dir(path), 0700); err != nil {
+		return nil, err
+	}
+	lockFD, err := syscall.Open(path+".lock", syscall.O_CREAT|syscall.O_RDWR|syscall.O_NOFOLLOW, 0600)
+	if err != nil {
+		return nil, err
+	}
+	lock := os.NewFile(uintptr(lockFD), path+".lock")
+	lockStat, err := lock.Stat()
+	if err != nil || !lockStat.Mode().IsRegular() || lockStat.Mode().Perm()&0077 != 0 {
+		_ = lock.Close()
+		return nil, fmt.Errorf("unsafe PF journal lock file")
+	}
+	if err := syscall.Flock(lockFD, syscall.LOCK_EX|syscall.LOCK_NB); err != nil {
+		_ = lock.Close()
+		return nil, fmt.Errorf("PF generation journal already open: %w", err)
+	}
+	j := &udpGenerationJournal{path: path, entries: make(map[string]udpGenerationEntry), lockFile: lock}
+	fd, err := syscall.Open(path, syscall.O_RDONLY|syscall.O_NOFOLLOW, 0)
+	var f *os.File
+	if err == nil {
+		f = os.NewFile(uintptr(fd), path)
+	}
+	if os.IsNotExist(err) {
+		return j, nil
+	}
+	if err != nil {
+		_ = lock.Close()
+		return nil, err
+	}
+	defer f.Close()
+	st, err := f.Stat()
+	if err != nil {
+		_ = lock.Close()
+		return nil, err
+	}
+	if st.Size() > 4<<20 {
+		_ = lock.Close()
+		return nil, fmt.Errorf("PF generation journal exceeds size limit")
+	}
+	if !st.Mode().IsRegular() || st.Mode().Perm()&0077 != 0 {
+		_ = lock.Close()
+		return nil, fmt.Errorf("unsafe PF generation journal permissions/type")
+	}
+	dec := json.NewDecoder(io.LimitReader(f, 4<<20))
+	var data udpGenerationJournalFile
+	if err = dec.Decode(&data); err != nil {
+		_ = lock.Close()
+		return nil, fmt.Errorf("decode PF generation journal: %w", err)
+	}
+	if data.Version != 1 || data.Anchors == nil {
+		_ = lock.Close()
+		return nil, fmt.Errorf("unsupported PF generation journal")
+	}
+	if dec.Decode(new(any)) != io.EOF {
+		_ = lock.Close()
+		return nil, fmt.Errorf("trailing PF generation journal data")
+	}
+	seenTokens := make(map[string]string)
+	for anchor, e := range data.Anchors {
+		if !validUDPJournalAnchor(anchor) || !validUDPLabel(e.Active) {
+			_ = lock.Close()
+			return nil, fmt.Errorf("invalid PF generation journal entry")
+		}
+		if (e.Active == "") != (e.Fingerprint == "") {
+			_ = lock.Close()
+			return nil, fmt.Errorf("inconsistent active PF generation journal entry")
+		}
+		if e.Active != "" {
+			if previous, exists := seenTokens[e.Active]; exists {
+				_ = lock.Close()
+				return nil, fmt.Errorf("PF generation label reused by %s and %s", previous, anchor)
+			}
+			seenTokens[e.Active] = anchor
+		}
+		seen := make(map[string]bool, len(e.Retired))
+		for _, r := range e.Retired {
+			if !validUDPLabel(r) {
+				_ = lock.Close()
+				return nil, fmt.Errorf("invalid retired PF owner")
+			}
+			if previous, exists := seenTokens[r]; exists {
+				_ = lock.Close()
+				return nil, fmt.Errorf("PF owner label reused by %s and %s", previous, anchor)
+			}
+			seenTokens[r] = anchor
+			if r == e.Active || seen[r] {
+				_ = lock.Close()
+				return nil, fmt.Errorf("duplicate or active label in retired PF owners")
+			}
+			seen[r] = true
+		}
+		if len(e.Frontends) > 4096 {
+			_ = lock.Close()
+			return nil, fmt.Errorf("PF journal frontend history exceeds bound")
+		}
+		seenFrontends := make(map[string]bool)
+		for _, raw := range e.Frontends {
+			frontend, parseErr := netip.ParseAddrPort(raw)
+			if parseErr != nil || !frontend.IsValid() || frontend.Port() == 0 || frontend.String() != raw || seenFrontends[raw] {
+				_ = lock.Close()
+				return nil, fmt.Errorf("invalid or duplicate PF journal frontend")
+			}
+			seenFrontends[raw] = true
+		}
+		j.entries[anchor] = e
+	}
+	return j, nil
+}
+func validUDPLabel(s string) bool {
+	if s == "" {
+		return true
+	}
+	if len(s) != 28 || !strings.HasPrefix(s, "k8s-") {
+		return false
+	}
+	_, err := hex.DecodeString(s[4:])
+	return err == nil
+}
+func validUDPJournalAnchor(s string) bool {
+	return s != "" && len(s) < 1024 && !strings.Contains(s, "..") && !strings.HasPrefix(s, "/")
+}
+func (j *udpGenerationJournal) prepare(anchor, fingerprint string) (string, []string, error) {
+	if j == nil || !validUDPJournalAnchor(anchor) {
+		return "", nil, fmt.Errorf("invalid PF anchor or journal")
+	}
+	j.mu.Lock()
+	defer j.mu.Unlock()
+	if !validUDPJournalAnchor(anchor) {
+		return "", nil, fmt.Errorf("invalid PF anchor")
+	}
+	e := j.entries[anchor]
+	if j.dirty {
+		if err := j.saveLocked(); err != nil {
+			return "", nil, err
+		}
+		e = j.entries[anchor]
+	}
+	if fingerprint == "" {
+		if e.Active == "" && e.Fingerprint == "" {
+			return "", append([]string(nil), e.Retired...), nil
+		}
+		if e.Active != "" {
+			e.Retired = appendUnique(e.Retired, e.Active)
+		}
+		e.Active = ""
+		e.Fingerprint = ""
+		j.entries[anchor] = e
+		j.dirty = true
+		if err := j.saveLocked(); err != nil {
+			return "", nil, err
+		}
+		return "", append([]string(nil), e.Retired...), nil
+	}
+	if e.Active == "" || e.Fingerprint != fingerprint {
+		if e.Active != "" {
+			e.Retired = appendUnique(e.Retired, e.Active)
+		}
+		var token [12]byte
+		for {
+			if _, err := rand.Read(token[:]); err != nil {
+				return "", nil, err
+			}
+			candidate := "k8s-" + hex.EncodeToString(token[:])
+			if !j.tokenUsedLocked(candidate) {
+				e.Active = candidate
+				break
+			}
+		}
+		e.Fingerprint = fingerprint
+		j.entries[anchor] = e
+		j.dirty = true
+		if err := j.saveLocked(); err != nil {
+			return "", nil, err
+		}
+	}
+	return e.Active, append([]string(nil), e.Retired...), nil
+}
+func (j *udpGenerationJournal) close() error {
+	if j == nil || j.lockFile == nil {
+		return nil
+	}
+	j.mu.Lock()
+	f := j.lockFile
+	if j.dirty {
+		if err := j.saveLocked(); err != nil {
+			j.mu.Unlock()
+			return err
+		}
+	}
+	j.lockFile = nil
+	j.mu.Unlock()
+	_ = syscall.Flock(int(f.Fd()), syscall.LOCK_UN)
+	return f.Close()
+}
+func (j *udpGenerationJournal) tokenUsedLocked(token string) bool {
+	for _, e := range j.entries {
+		if e.Active == token {
+			return true
+		}
+		for _, retired := range e.Retired {
+			if retired == token {
+				return true
+			}
+		}
+	}
+	return false
+}
+func appendUnique(in []string, s string) []string {
+	for _, x := range in {
+		if x == s {
+			return in
+		}
+	}
+	return append(in, s)
+}
+func (j *udpGenerationJournal) saveLocked() error {
+	if err := os.MkdirAll(filepath.Dir(j.path), 0700); err != nil {
+		return err
+	}
+	if err := os.Chmod(filepath.Dir(j.path), 0700); err != nil {
+		return err
+	}
+	anchors := make(map[string]udpGenerationEntry, len(j.entries))
+	for k, v := range j.entries {
+		v.Retired = append([]string(nil), v.Retired...)
+		sort.Strings(v.Retired)
+		anchors[k] = v
+	}
+	data, err := json.Marshal(udpGenerationJournalFile{Version: 1, Anchors: anchors})
+	if err != nil {
+		return err
+	}
+	if len(data) > 4<<20 {
+		return fmt.Errorf("PF generation journal exceeds size limit")
+	}
+	tmp, err := os.CreateTemp(filepath.Dir(j.path), ".pf-generation-*")
+	if err != nil {
+		return err
+	}
+	name := tmp.Name()
+	defer os.Remove(name)
+	if err = tmp.Chmod(0600); err == nil {
+		_, err = tmp.Write(append(data, '\n'))
+	}
+	if err == nil {
+		err = tmp.Sync()
+	}
+	ce := tmp.Close()
+	if err == nil {
+		err = ce
+	}
+	if err != nil {
+		return err
+	}
+	if err = os.Rename(name, j.path); err != nil {
+		return err
+	}
+	dir, err := os.Open(filepath.Dir(j.path))
+	if err != nil {
+		return err
+	}
+	defer dir.Close()
+	if err := dir.Sync(); err != nil {
+		return err
+	}
+	j.dirty = false
+	return nil
+}
--- /dev/null
+++ pkg/proxy/pf/udp_generation_journal_test.go
@@ -0,0 +1,82 @@
+package pf
+
+import (
+	"os"
+	"path/filepath"
+	"testing"
+)
+
+func TestUDPGenerationJournalTransitionsAndRecovery(t *testing.T) {
+	path := filepath.Join(t.TempDir(), "db", "pf-generations.json")
+	j, err := openUDPGenerationJournal(path)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if _, err := openUDPGenerationJournal(path); err == nil {
+		t.Fatal("allowed concurrent process to own the same journal")
+	}
+	a, owners, err := j.prepare("kubernetes/service/ns/svc", "rules-A")
+	if err != nil {
+		t.Fatal(err)
+	}
+	if len(owners) != 0 || !validUDPLabel(a) {
+		t.Fatalf("A=%q owners=%v", a, owners)
+	}
+	same, _, err := j.prepare("kubernetes/service/ns/svc", "rules-A")
+	if err != nil || same != a {
+		t.Fatalf("same rules must retain token: %q %v", same, err)
+	}
+	if got, ret, err := j.prepare("kubernetes/service/ns/svc", ""); err != nil || got != "" || len(ret) != 1 || ret[0] != a {
+		t.Fatalf("A→empty got=%q retired=%v err=%v", got, ret, err)
+	}
+	if err := j.close(); err != nil {
+		t.Fatal(err)
+	}
+	j, err = openUDPGenerationJournal(path)
+	if err != nil {
+		t.Fatal(err)
+	}
+	b, ret, err := j.prepare("kubernetes/service/ns/svc", "rules-B")
+	if err != nil {
+		t.Fatal(err)
+	}
+	if b == a || len(ret) != 1 || ret[0] != a {
+		t.Fatalf("A→empty→B token reuse/lost ownership: A=%s B=%s retired=%v", a, b, ret)
+	}
+	_, ret, err = j.prepare("kubernetes/service/ns/svc", "rules-A")
+	if err != nil {
+		t.Fatal(err)
+	}
+	if len(ret) != 2 || ret[0] == ret[1] {
+		t.Fatalf("reappearing A reused owner: %v", ret)
+	}
+	st, err := os.Stat(path)
+	if err != nil {
+		t.Fatal(err)
+	}
+	if err := j.close(); err != nil {
+		t.Fatal(err)
+	}
+	if st.Mode().Perm() != 0600 {
+		t.Fatalf("journal mode %o", st.Mode().Perm())
+	}
+}
+func TestUDPGenerationJournalRejectsUnsafeJournal(t *testing.T) {
+	path := filepath.Join(t.TempDir(), "bad.json")
+	if err := os.WriteFile(path, []byte(`{"version":1,"anchors":{}}`), 0644); err != nil {
+		t.Fatal(err)
+	}
+	// The package builder runs under umask 077; explicitly create the unsafe mode.
+	if err := os.Chmod(path, 0644); err != nil {
+		t.Fatal(err)
+	}
+	if _, err := openUDPGenerationJournal(path); err == nil {
+		t.Fatal("accepted permissive journal mode")
+	}
+	if _, _, err := (*udpGenerationJournal)(nil).prepare("x", "y"); err == nil {
+		t.Fatal("accepted nil journal")
+	}
+	if validUDPLabel("k8s-not-a-hex-generation-label") {
+		t.Fatal("accepted malformed owner label")
+	}
+}
--- pkg/proxy/pf/udp_service_cleanup.go.orig
+++ pkg/proxy/pf/udp_service_cleanup.go
@@ -44,9 +44,6 @@
 			}
 			serving[netip.AddrPortFrom(addr.Unmap(), uint16(ep.Port()))] = true
 		}
-		if len(serving) == 0 {
-			continue
-		}
 		key := netip.AddrPortFrom(ip.Unmap(), uint16(svc.Port()))
 		if _, duplicate := out[key]; duplicate {
 			return nil, 0, fmt.Errorf("ambiguous UDP Service frontend")
@@ -80,6 +77,155 @@
 	return out, unsupportedNodeIPs, nil
 }
 
+// udpServiceAnchors provides exact current frontend ownership for the state
+// planner. Deleted services are intentionally absent: without their former
+// frontend identity the planner cannot safely attribute a tuple to an anchor.
+func udpServiceAnchors(services proxy.ServicePortMap, nodeIPs []net.IP) (map[netip.AddrPort]string, error) {
+	out := make(map[netip.AddrPort]string)
+	for _, svc := range services {
+		if svc.Protocol() != v1.ProtocolUDP {
+			continue
+		}
+		info, ok := svc.(*servicePortInfo)
+		if !ok || info.anchorName == "" {
+			return nil, fmt.Errorf("UDP service lacks PF anchor identity")
+		}
+		ip, valid := netip.AddrFromSlice(svc.ClusterIP())
+		wantV4 := valid && ip.Unmap().Is4()
+		if valid {
+			key := netip.AddrPortFrom(ip.Unmap(), uint16(svc.Port()))
+			if prior, exists := out[key]; exists && prior != "cni-rdr/"+info.anchorName {
+				return nil, fmt.Errorf("ambiguous UDP frontend anchor")
+			}
+			out[key] = "cni-rdr/" + info.anchorName
+		}
+		if svc.NodePort() == 0 {
+			continue
+		}
+		for _, nodeIP := range nodeIPs {
+			ip, valid := netip.AddrFromSlice(nodeIP)
+			if !valid {
+				continue
+			}
+			ip = ip.Unmap()
+			if ip.Is4() != wantV4 || ip.IsLoopback() || (ip.Is6() && !ip.IsGlobalUnicast()) {
+				continue
+			}
+			key := netip.AddrPortFrom(ip, uint16(svc.NodePort()))
+			if prior, exists := out[key]; exists && prior != "cni-rdr/"+info.anchorName {
+				return nil, fmt.Errorf("ambiguous UDP frontend anchor")
+			}
+			out[key] = "cni-rdr/" + info.anchorName
+		}
+	}
+	return out, nil
+}
+
+func rememberUDPServiceFrontends(journal *udpGenerationJournal, services proxy.ServicePortMap, nodeIPs []net.IP) error {
+	anchors, err := udpServiceAnchors(services, nodeIPs)
+	if err != nil {
+		return err
+	}
+	byAnchor := make(map[string][]netip.AddrPort)
+	for frontend, anchor := range anchors {
+		byAnchor[anchor] = append(byAnchor[anchor], frontend)
+	}
+	for anchor, frontends := range byAnchor {
+		if err := journal.rememberFrontends(anchor, frontends); err != nil {
+			return err
+		}
+	}
+	return nil
+}
+
+// cleanupUDPConditionalPlans groups only states whose exact current frontend
+// maps to a current Service anchor. Journal history supplies candidate prior
+// owners; the native transaction independently snapshots that anchor's active
+// generation and the kernel performs the final atomic comparison.
+func cleanupUDPConditionalPlans(ctx context.Context, serving map[netip.AddrPort]map[netip.AddrPort]bool, anchors map[netip.AddrPort]string, inventory func(context.Context) (udpPlanInventory, error), journal *udpGenerationJournal, remove func(context.Context, []udpPFAnchorCleanup) (udpPFTransactionResult, error)) (udpExistingCleanupResult, error) {
+	result := udpExistingCleanupResult{}
+	if ctx == nil || inventory == nil || journal == nil || remove == nil {
+		return result, fmt.Errorf("missing conditional cleanup dependency")
+	}
+	historical, err := journal.historicalFrontends()
+	if err != nil {
+		return result, err
+	}
+	for frontend, historicalAnchor := range historical {
+		if currentAnchor, exists := anchors[frontend]; exists && currentAnchor != historicalAnchor {
+			return result, fmt.Errorf("UDP frontend is assigned to multiple PF anchors")
+		}
+		anchors[frontend] = historicalAnchor
+		if _, exists := serving[frontend]; !exists {
+			// No current Service owns this frontend. It is an explicit empty
+			// endpoint set, so its former states are eligible only under the
+			// retired owner label and the kernel's PF_UDP_COND_NO_RULES path.
+			serving[frontend] = map[netip.AddrPort]bool{}
+		}
+	}
+	snapshot, err := inventory(ctx)
+	if err != nil {
+		return result, err
+	}
+	if !snapshot.Complete || snapshot.LocalCreator == 0 {
+		return result, fmt.Errorf("incomplete PF inventory")
+	}
+	byAnchor := make(map[string][]udpObservedState)
+	for _, state := range snapshot.States {
+		if err := ctx.Err(); err != nil {
+			return result, err
+		}
+		if state.Protocol != 17 {
+			continue
+		}
+		dst, backend := state.Wire.Address[1], state.Stack.Address[1]
+		if state.Direction == 2 {
+			dst, backend = state.Stack.Address[0], state.Wire.Address[0]
+		}
+		endpoints, relevant := serving[dst]
+		if !relevant || state.Creator != snapshot.LocalCreator || state.ID == 0 || (state.Direction != 1 && state.Direction != 2) || state.Wire.RoutingDomain != 0 || state.Stack.RoutingDomain != 0 || !backend.Addr().IsValid() || (backend.Addr().Is6() && !backend.Addr().IsGlobalUnicast()) || backend.Addr().Unmap().Is4() != dst.Addr().Unmap().Is4() {
+			if relevant {
+				result.Unsupported++
+			}
+			continue
+		}
+		if backend == dst || endpoints[backend] {
+			if backend == dst {
+				result.Unsupported++
+			}
+			continue
+		}
+		anchor := anchors[dst]
+		if anchor == "" {
+			result.Unsupported++
+			continue
+		}
+		byAnchor[anchor] = append(byAnchor[anchor], state)
+	}
+	plans := make([]udpPFAnchorCleanup, 0, len(byAnchor))
+	for anchor, states := range byAnchor {
+		owners, err := journal.retiredOwners(anchor)
+		if err != nil {
+			return result, err
+		}
+		if len(owners) == 0 {
+			result.Unsupported += len(states)
+			continue
+		}
+		plans = append(plans, udpPFAnchorCleanup{Anchor: anchor, States: states, RetiredOwners: owners})
+	}
+	result.Selected = 0
+	for _, p := range plans {
+		result.Selected += len(p.States)
+	}
+	if result.Selected == 0 {
+		return result, nil
+	}
+	r, err := remove(ctx, plans)
+	result.Deleted = r.Deleted
+	return result, err
+}
+
 // Existing DIOCKILLSTATES deletes by exact ID+creator, NOT by atomic tuple
 // comparison. Selection assumes the ordinary exclusive Kubernetes Service IP
 // ownership model. It cannot prove retained match-rule ownership against an
