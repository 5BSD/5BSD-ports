//go:build test

package server

import (
	"net"
	"runtime"
	"testing"

	cnicurrent "github.com/containernetworking/cni/pkg/types/100"
)

func TestAddressValidationPortable(t *testing.T) {
	for _, tc := range []struct {
		name  string
		ip    net.IP
		mask  net.IPMask
		valid bool
	}{
		{"ipv4", net.ParseIP("192.0.2.1"), net.CIDRMask(24, 32), true},
		{"ipv4 default", net.ParseIP("192.0.2.1"), net.CIDRMask(0, 32), true},
		{"ipv4 host", net.ParseIP("192.0.2.1"), net.CIDRMask(32, 32), true},
		{"ipv6", net.ParseIP("2001:db8::1"), net.CIDRMask(64, 128), true},
		{"ipv6 default", net.ParseIP("2001:db8::1"), net.CIDRMask(0, 128), true},
		{"ipv6 host", net.ParseIP("2001:db8::1"), net.CIDRMask(128, 128), true},
		{"mapped 96", net.ParseIP("::ffff:192.0.2.1"), net.CIDRMask(96, 128), true},
		{"mapped 128", net.ParseIP("::ffff:192.0.2.1"), net.CIDRMask(128, 128), true},
		{"mapped 95", net.ParseIP("::ffff:192.0.2.1"), net.CIDRMask(95, 128), false},
		{"missing", nil, nil, false},
		{"v6 v4 mask", net.ParseIP("2001:db8::1"), net.CIDRMask(24, 32), false},
		{"noncontiguous", net.ParseIP("192.0.2.1"), net.IPMask{255, 0, 255, 0}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			r := &cnicurrent.Result{IPs: []*cnicurrent.IPConfig{{Address: net.IPNet{IP: tc.ip, Mask: tc.mask}}}}
			err := validateNetworkIPs(r)
			want := tc.valid || runtime.GOOS != "freebsd"
			if (err == nil) != want {
				t.Fatalf("valid=%v GOOS=%s err=%v", want, runtime.GOOS, err)
			}
		})
	}
}
