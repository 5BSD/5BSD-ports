--- pkg/proxy/pf/proxier.go.orig
+++ pkg/proxy/pf/proxier.go
@@ -17,12 +17,14 @@
 package pf
 
 import (
-	"bytes"
 	"context"
 	"crypto/sha256"
 	"encoding/base32"
+	"errors"
 	"fmt"
 	"net"
+	"os"
+	"sort"
 	"strconv"
 	"strings"
 	"sync"
@@ -52,11 +54,12 @@
 	// The following fields are computed and stored for performance reasons.
 	nameString string
 	anchorName string
+	serviceUID string
 }
 
 // returns a new proxy.ServicePort which abstracts a serviceInfo
 func newServiceInfo(port *v1.ServicePort, service *v1.Service, bsvcPortInfo *proxy.BaseServicePortInfo, ipFamily v1.IPFamily) proxy.ServicePort {
-	svcPort := &servicePortInfo{BaseServicePortInfo: bsvcPortInfo}
+	svcPort := &servicePortInfo{BaseServicePortInfo: bsvcPortInfo, serviceUID: string(service.UID)}
 
 	// Store the following for performance reasons.
 	svcName := types.NamespacedName{Namespace: service.Namespace, Name: service.Name}
@@ -107,10 +110,14 @@
 	endpointsChanges *proxy.EndpointsChangeTracker
 	serviceChanges   *proxy.ServiceChangeTracker
 
-	mu             sync.Mutex // protects the following fields
-	svcPortMap     proxy.ServicePortMap
-	endpointsMap   proxy.EndpointsMap
-	topologyLabels map[string]string
+	mu         sync.Mutex // protects the following fields
+	svcPortMap proxy.ServicePortMap
+	// Retain failed deletions after the service change tracker consumes them.
+	pendingStaleAnchors sets.String
+	udpOwnership        *udpJournal
+	udpCleanup          *udpReconciliation
+	endpointsMap        proxy.EndpointsMap
+	topologyLabels      map[string]string
 	// endpointSlicesSynced, and servicesSynced are set to true when
 	// corresponding objects are synced after startup. This is used to avoid
 	// updating pf with some partial data after kube-proxy restart.
@@ -160,6 +167,7 @@
 	recorder events.EventRecorder,
 	healthzServer *healthcheck.ProxyHealthServer,
 	nodePortAddressStrings []string,
+	nodePodCIDRs ...string,
 ) (*Proxier, error) {
 	logger := klog.LoggerWithValues(klog.FromContext(ctx), "ipFamily", ipFamily)
 	nodePortAddresses := proxyutil.NewNodePortAddresses(ipFamily, nodePortAddressStrings)
@@ -189,6 +197,29 @@
 		logger:              logger,
 	}
 
+	if directory := os.Getenv("FIVEBSD_PF_JOURNAL_DIR"); directory != "" {
+		identity, err := exec.Command("sysctl", "-n", "kern.hostuuid", "kern.boottime").CombinedOutput()
+		if err != nil {
+			return nil, fmt.Errorf("UDP journal boot identity: %w", err)
+		}
+		if len(strings.Split(strings.TrimSpace(string(identity)), "\n")) != 2 {
+			return nil, fmt.Errorf("incomplete UDP journal host/boot identity")
+		}
+		journal, err := openUDPJournal(directory, string(ipFamily), strings.TrimSpace(string(identity)))
+		if err != nil {
+			return nil, err
+		}
+		proxier.udpOwnership = journal
+		logger.Info("Experimental UDP ownership journal enabled; state invalidation remains disabled", "directory", directory)
+	}
+	cleanup, err := newUDPReconciliation(os.Getenv("FIVEBSD_PF_UDP_CLEANUP"), proxier.udpOwnership, ipFamily, nodePodCIDRs)
+	if err != nil {
+		if proxier.udpOwnership != nil && proxier.udpOwnership.lock != nil {
+			proxier.udpOwnership.lock.Close()
+		}
+		return nil, err
+	}
+	proxier.udpCleanup = cleanup
 	logger.V(2).Info("PF sync params", "minSyncPeriod", minSyncPeriod, "syncPeriod", syncPeriod, "maxSyncPeriod", proxyutil.FullSyncPeriod)
 	proxier.syncRunner = runner.NewBoundedFrequencyRunner("sync-runner", proxier.syncProxyRules, minSyncPeriod, syncPeriod, proxyutil.FullSyncPeriod)
 
@@ -207,7 +238,11 @@
 	recorder events.EventRecorder,
 	healthzServer *healthcheck.ProxyHealthServer,
 	nodePortAddresses []string,
+	nodePodCIDRs ...string,
 ) (proxy.Provider, error) {
+	if os.Getenv("FIVEBSD_PF_UDP_CLEANUP") != "" {
+		return nil, fmt.Errorf("UDP cleanup dual-stack policy unqualified")
+	}
 	ipv4Proxier, err := NewProxier(
 		ctx,
 		v1.IPv4Protocol,
@@ -220,6 +255,7 @@
 		recorder,
 		healthzServer,
 		nodePortAddresses,
+		nodePodCIDRs...,
 	)
 	if err != nil {
 		return nil, fmt.Errorf("unable to create ipv4 proxier: %v", err)
@@ -236,6 +272,7 @@
 		recorder,
 		healthzServer,
 		nodePortAddresses,
+		nodePodCIDRs...,
 	)
 	if err != nil {
 		return nil, fmt.Errorf("unable to create ipv6 proxier: %v", err)
@@ -260,8 +297,7 @@
 		anchor = strings.TrimSpace(anchor)
 		if strings.HasPrefix(anchor, "cni-rdr/kube-svc-") {
 			klog.V(2).Infof("deleting PF anchor %s", anchor)
-			cmd := exec.Command("pfctl", "-a", anchor, "-F", "nat")
-			err := cmd.Run()
+			err := clearServiceAnchor(exec, anchor)
 			if err != nil {
 				klog.Errorf("deleting anchor %s: %v", anchor, err)
 				encounteredError = true
@@ -408,21 +444,25 @@
 }
 
 func (proxier *Proxier) redirectRule(af, proto string, destinationIP net.IP, destinationPort int, targetIPs string, targetPort int) {
-	proxier.pfData.Write(
-		"rdr", af, "proto", proto,
-		"from any to", destinationIP.String(),
-		"port", strconv.Itoa(destinationPort),
-		"->", targetIPs, "port", strconv.Itoa(targetPort),
-	)
+	// 5BSD uses OpenBSD PF translation on filter rules. Cover forwarded
+	// pod traffic and connections originating on the node.
+	for _, direction := range []string{"in", "out"} {
+		proxier.pfData.Write(
+			"match", direction, af, "proto", proto,
+			"from any to", destinationIP.String(),
+			"port", strconv.Itoa(destinationPort),
+			"rdr-to", targetIPs, "port", strconv.Itoa(targetPort), "round-robin",
+		)
+	}
 }
 
 func (proxier *Proxier) natRule(af, proto string, targetIPs string, targetPort int) {
 	proxier.pfData.Write(
-		"nat", af, "proto", proto,
+		"match out", af, "proto", proto,
 		"from", proxier.localDetector.IfNotLocal(),
 		"to", targetIPs,
 		"port", strconv.Itoa(targetPort),
-		"->", proxier.localDetector.ToAddress(),
+		"nat-to", proxier.localDetector.ToAddress(),
 	)
 }
 
@@ -439,6 +479,10 @@
 		return nil
 	}
 
+	if proxier.udpCleanup != nil {
+		proxier.udpCleanup.unavailable = map[string]string{}
+		defer proxier.scheduleUDPCleanup()
+	}
 	// Keep track of how long syncs take.
 	start := time.Now()
 
@@ -458,6 +502,10 @@
 	// Get a pre-update list of anchors - we will remove entries from this
 	// set for each active anchor and what remains can be removed.
 	staleAnchors := sets.NewString()
+	staleAnchors.Insert(proxier.pendingStaleAnchors.List()...)
+	if proxier.udpOwnership != nil {
+		staleAnchors.Insert(proxier.udpOwnership.anchors()...)
+	}
 	for _, svc := range proxier.svcPortMap {
 		if svcInfo, ok := svc.(*servicePortInfo); ok {
 			staleAnchors.Insert(svcInfo.anchorName)
@@ -468,16 +516,21 @@
 	proxier.svcPortMap.Update(proxier.serviceChanges)
 	proxier.endpointsMap.Update(proxier.endpointsChanges)
 
-	// TODO: figure out how to delete anchors for stale services
+	// Preserve errors so the bounded runner schedules its normal retry.
+	var syncErrors []error
 
 	proxier.logger.V(2).Info("Syncing pf rules")
 
-	//
-	// Below this point we will not return until we try to write the pf rules.
+	// Preserve the last rules if interface discovery fails; an incomplete list
+	// would silently remove NodePort rules from otherwise healthy Services.
 	nodeIPs, err := proxier.nodePortAddresses.GetNodeIPs(proxier.networkInterfacer)
 	if err != nil {
 		klog.ErrorS(err, "Failed to get node ip address matching nodeport cidrs, services with nodeport may not work as intended", "CIDRs", proxier.nodePortAddresses)
-	}
+		proxier.pendingStaleAnchors = staleAnchors
+		return fmt.Errorf("discover NodePort addresses: %w", err)
+	}
+
+	sort.Slice(nodeIPs, func(i, j int) bool { return nodeIPs[i].String() < nodeIPs[j].String() })
 
 	// Build rules for each service-port.
 	for svcName, svc := range proxier.svcPortMap {
@@ -503,71 +556,15 @@
 			klog.Infof("allLocallyReachableEndpoints: %v", allLocallyReachableEndpoints)
 		}
 
-		// Note: we can only redirect traffic to a single port with
-		// PF. We choose the largest group here - external load
-		// balancing would be needed to spread traffic across multiple
-		// ports.
-		endpointsByPort := map[int][]proxy.Endpoint{}
-		for _, ep := range allLocallyReachableEndpoints {
-			port := ep.Port()
-			endpointsByPort[port] = append(endpointsByPort[port], ep)
-		}
-		targetEndpoints := []proxy.Endpoint{}
-		targetPort := 0
-		for port, eps := range endpointsByPort {
-			if len(eps) > len(targetEndpoints) {
-				targetEndpoints = eps
-				targetPort = port
-			}
-		}
-		if len(targetEndpoints) == 0 {
-			continue
-		}
-
-		// Format this list for the redirect rule(s)
-		ips := []string{}
-		for _, ep := range targetEndpoints {
-			ips = append(ips, ep.IP())
-		}
-		redirHosts := "{ " + strings.Join(ips, ", ") + " }"
-
+		// An existing Service with no eligible endpoints still owns its ports.
+		// Emit explicit policy drops instead of exposing an unrelated node listener.
 		af := "inet"
 		if proxier.ipFamily == v1.IPv6Protocol {
 			af = "inet6"
 		}
-
-		var proto string
-		switch svcInfo.Protocol() {
-		case v1.ProtocolTCP:
-			proto = "tcp"
-		case v1.ProtocolUDP:
-			proto = "udp"
-		case v1.ProtocolSCTP:
-			proto = "sctp"
-		}
-
-		// We need to redirect the service ip+port and optionally also
-		// the node port address+port
+		proto := strings.ToLower(string(svcInfo.Protocol()))
 		proxier.pfData.Reset()
-		proxier.redirectRule(af, proto, svcInfo.ClusterIP(), svcInfo.Port(), redirHosts, targetPort)
-		if svcInfo.NodePort() != 0 {
-			for _, ip := range nodeIPs {
-				// Don't try to redirect ::1/128 or 127.0.0.0/8
-				if ip.IsLoopback() {
-					continue
-				}
-				proxier.redirectRule(af, proto, ip, svcInfo.NodePort(), redirHosts, targetPort)
-			}
-			// Remove the NAT rules for now. The default
-			// LocalModeClusterCIDR would change the source address
-			// of all incoming connections to node-port services to
-			// a single address which is likely to result in
-			// asymmetric routing for nodes which don't own that
-			// address which will not work since the return path
-			// will not be able to reverse the NAT.
-
-			// proxier.natRule(af, proto, redirHosts, targetPort)
-		}
+		proxier.writePolicyRules(af, proto, svcInfo, nodeIPs, clusterEndpoints, localEndpoints)
 
 		if proxier.logger.V(2).Enabled() {
 			klog.Infof("pfctl -a cni-rdr/%s -f - <EOF", svcInfo.anchorName)
@@ -578,22 +575,68 @@
 			klog.Infof("EOF")
 		}
 		input := proxier.pfData.Bytes()
-		cmd := proxier.exec.Command("pfctl", "-a", "cni-rdr/"+svcInfo.anchorName, "-f", "-")
-		cmd.SetStdin(bytes.NewReader(input))
-		output, err := cmd.CombinedOutput()
+		load := func(rules string) error {
+			cmd := proxier.exec.Command("pfctl", "-a", "cni-rdr/"+svcInfo.anchorName, "-f", "-")
+			cmd.SetStdin(strings.NewReader(rules))
+			output, err := cmd.CombinedOutput()
+			if err != nil {
+				return fmt.Errorf("load service anchor %s: %w: %s", svcInfo.anchorName, err, output)
+			}
+			return nil
+		}
+		var err error
+		if proxier.udpOwnership != nil && svcInfo.Protocol() == v1.ProtocolUDP {
+			read := func() (string, error) {
+				output, err := proxier.exec.Command("pfctl", "-a", "cni-rdr/"+svcInfo.anchorName, "-sr").CombinedOutput()
+				return string(output), err
+			}
+			err = proxier.applyUDPPolicy(svcInfo.anchorName, svcInfo.serviceUID, string(input), svcInfo, clusterEndpoints, localEndpoints, read, load)
+		} else {
+			err = load(string(input))
+		}
 		if err != nil {
-			klog.Errorf("error loading rules input: '%s', output: %s, err: %v", input, output, err)
-		}
-	}
-	for a := range staleAnchors {
+			syncErrors = append(syncErrors, err)
+		}
+
+		if err == nil && (!svcInfo.ExternalPolicyLocal() || svcInfo.NodePort() == 0) {
+			// PF creates automatic tables for multi-endpoint redirect pools.
+			// Delete only the obsolete policy table; flushing all tables breaks them.
+			if err := proxier.exec.Command("pfctl", "-a", "cni-rdr/"+svcInfo.anchorName, "-t", "local_sources", "-T", "kill").Run(); err != nil {
+				klog.Errorf("error clearing unused policy tables: %v", err)
+				syncErrors = append(syncErrors, fmt.Errorf("clear unused policy table for %s: %w", svcInfo.anchorName, err))
+			}
+		}
+	}
+	proxier.pendingStaleAnchors = sets.NewString()
+	for _, a := range staleAnchors.List() {
 		proxier.logger.V(2).Info("deleting PF anchor", a)
-		cmd := proxier.exec.Command("pfctl", "-a", "cni-rdr/"+a, "-F", "nat")
-		err := cmd.Run()
+		var err error
+		if proxier.udpOwnership != nil && proxier.udpOwnership.data.Anchors[a] != nil {
+			read := func() (string, error) {
+				output, err := proxier.exec.Command("pfctl", "-a", "cni-rdr/"+a, "-sr").CombinedOutput()
+				return string(output), err
+			}
+			load := func(rules string) error {
+				cmd := proxier.exec.Command("pfctl", "-a", "cni-rdr/"+a, "-f", "-")
+				cmd.SetStdin(strings.NewReader(rules))
+				return cmd.Run()
+			}
+			err = proxier.applyUDPAbsence(a, read, load)
+			if err == nil {
+				err = clearServiceTables(proxier.exec, "cni-rdr/"+a)
+			}
+		} else {
+			err = clearServiceAnchor(proxier.exec, "cni-rdr/"+a)
+		}
 		if err != nil {
-			klog.Errorf("error flushing rules, err: %v", err)
-		}
-	}
-	return nil
+			proxier.pendingStaleAnchors.Insert(a)
+			syncErrors = append(syncErrors, fmt.Errorf("delete service anchor %s: %w", a, err))
+		}
+	}
+	if err := proxier.reconcileUDPCleanup(context.Background()); err != nil {
+		syncErrors = append(syncErrors, err)
+	}
+	return errors.Join(syncErrors...)
 }
 
 func (proxier *Proxier) writeServiceToEndpointRules(svcPortNameString string, svcInfo proxy.ServicePort, endpoints []proxy.Endpoint, args []string) {
