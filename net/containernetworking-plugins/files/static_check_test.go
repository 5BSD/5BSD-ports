package main

import (
	"fmt"
	"github.com/containernetworking/cni/pkg/skel"
	"testing"
)

func TestCmdCheckConfiguredAddress(t *testing.T) {
	cases := []struct {
		name, ips string
		ok        bool
	}{
		{"missing", `[]`, false},
		{"wrong", `[{"address":"192.0.2.3/24","gateway":"192.0.2.1"}]`, false},
		{"gateway mismatch", `[{"address":"192.0.2.2/24","gateway":"192.0.2.9"}]`, false},
		{"present", `[{"address":"192.0.2.2/24","gateway":"192.0.2.1"}]`, true},
		{"wrong prefix", `[{"address":"192.0.2.2/32","gateway":"192.0.2.1"}]`, false},
		{"matching interface", `[{"address":"192.0.2.2/24","gateway":"192.0.2.1","interface":1}]`, true},
		{"matching sandbox", `[{"address":"192.0.2.2/24","gateway":"192.0.2.1","interface":2}]`, true},
		{"wrong sandbox", `[{"address":"192.0.2.2/24","gateway":"192.0.2.1","interface":3}]`, false},
		{"wrong interface", `[{"address":"192.0.2.2/24","gateway":"192.0.2.1","interface":0}]`, false},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			conf := fmt.Sprintf(`{"cniVersion":"1.0.0","name":"x","type":"bridge","ipam":{"type":"static","addresses":[{"address":"192.0.2.2/24","gateway":"192.0.2.1"}]},"prevResult":{"cniVersion":"1.0.0","interfaces":[{"name":"other0"},{"name":"eth0"},{"name":"eth0","sandbox":"/jail/expected"},{"name":"eth0","sandbox":"/jail/other"}],"ips":%s}}`, c.ips)
			err := cmdCheck(&skel.CmdArgs{IfName: "eth0", Netns: "/jail/expected", StdinData: []byte(conf)})
			if (err == nil) != c.ok {
				t.Fatalf("cmdCheck returned %v, want success=%v", err, c.ok)
			}
		})
	}
}

func TestCmdCheckConfiguredAddressLegacy04(t *testing.T) {
 for _, tc := range []struct{name, address string; ok bool}{
  {"unindexed matching", "192.0.2.2/24", true},
  {"unindexed wrong prefix", "192.0.2.2/32", false},
  {"unindexed wrong address", "192.0.2.3/24", false},
 } {
  t.Run(tc.name, func(t *testing.T) {
   conf:=fmt.Sprintf(`{"cniVersion":"0.4.0","name":"x","type":"bridge","ipam":{"type":"static","addresses":[{"address":"192.0.2.2/24","gateway":"192.0.2.1"}]},"prevResult":{"cniVersion":"0.4.0","ips":[{"version":"4","address":"%s","gateway":"192.0.2.1"}]}}`,tc.address)
   err:=cmdCheck(&skel.CmdArgs{IfName:"eth0",Netns:"/jail/expected",StdinData:[]byte(conf)})
   if (err==nil)!=tc.ok {t.Fatalf("cmdCheck returned %v, want success=%v",err,tc.ok)}
  })
 }
}
