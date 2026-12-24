package main

import (
	"fmt"
	"github.com/containernetworking/cni/pkg/skel"
	"testing"
)

func TestCmdCheckGatewayFromCNIArgs(t *testing.T) {
	for _, tc := range []struct {
		name, gateway string
		ok            bool
	}{
		{"matching IPv4", "192.0.2.1", true},
		{"wrong IPv4", "192.0.2.9", false},
		{"missing IPv4", "", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			conf := fmt.Sprintf(`{"cniVersion":"1.0.0","name":"x","type":"bridge","ipam":{"type":"static","addresses":[{"address":"192.0.2.2/24"}]},"prevResult":{"cniVersion":"1.0.0","ips":[{"address":"192.0.2.2/24","gateway":%q}]}}`, tc.gateway)
			err := cmdCheck(&skel.CmdArgs{IfName: "eth0", Args: "GATEWAY=192.0.2.1", StdinData: []byte(conf)})
			if (err == nil) != tc.ok {
				t.Fatalf("cmdCheck returned %v; want success=%v", err, tc.ok)
			}
		})
	}
}
