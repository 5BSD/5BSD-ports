package main

import (
	current "github.com/containernetworking/cni/pkg/types/100"
	"net"
	"testing"
)

func TestExplicitGatewayAssignedConflict(t *testing.T) {
	cases := []struct {
		name             string
		addrs            []string
		gateway          string
		bridgeOwns, fail bool
	}{
		{"v4-self", []string{"192.0.2.5/24"}, "192.0.2.5", true, true},
		{"v6-self", []string{"2001:db8::5/64"}, "2001:db8::5", true, true},
		{"v4-other", []string{"192.0.2.5/24", "192.0.2.6/24"}, "192.0.2.6", true, true},
		{"v6-other", []string{"2001:db8::5/64", "2001:db8::6/64"}, "2001:db8::6", true, true},
		{"v4-valid", []string{"192.0.2.5/24"}, "192.0.2.1", true, false},
		{"v6-valid", []string{"2001:db8::5/64"}, "2001:db8::1", true, false},
		{"external-gateway", []string{"192.0.2.5/24"}, "192.0.2.5", false, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			r := &current.Result{}
			for _, addr := range tc.addrs {
				ip, n, err := net.ParseCIDR(addr)
				if err != nil {
					t.Fatal(err)
				}
				n.IP = ip
				r.IPs = append(r.IPs, &current.IPConfig{Address: *n})
			}
			r.IPs[0].Gateway = net.ParseIP(tc.gateway)
			_, _, err := calcGateways(r, &NetConf{IsGW: tc.bridgeOwns})
			if (err != nil) != tc.fail {
				t.Fatalf("error %v, want failure %v", err, tc.fail)
			}
		})
	}
}
