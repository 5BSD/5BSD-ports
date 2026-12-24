//go:build freebsd && test

package server

import (
	"context"
	"encoding/json"
	"errors"
	"net"
	"strings"
	"testing"

	cnicurrent "github.com/containernetworking/cni/pkg/types/100"
	"github.com/cri-o/cri-o/internal/hostport"
	"github.com/cri-o/cri-o/internal/lib/sandbox"
	ocimock "github.com/cri-o/cri-o/test/mocks/ocicni"
	"github.com/cri-o/ocicni/pkg/ocicni"
	"go.uber.org/mock/gomock"
)

func TestCNIAddressValidation(t *testing.T) {
	cases := []struct {
		name  string
		addr  net.IPNet
		valid bool
	}{
		{"missing", net.IPNet{}, false},
		{"short IP", net.IPNet{IP: net.IP{1, 2, 3}, Mask: net.CIDRMask(24, 32)}, false},
		{"noncontiguous mask", net.IPNet{IP: net.ParseIP("192.0.2.1"), Mask: net.IPMask{255, 0, 255, 0}}, false},
		{"v6 with v4 mask", net.IPNet{IP: net.ParseIP("2001:db8::1"), Mask: net.CIDRMask(24, 32)}, false},
		{"v4", net.IPNet{IP: net.ParseIP("192.0.2.1"), Mask: net.CIDRMask(24, 32)}, true},
		{"v4 default mask", net.IPNet{IP: net.ParseIP("192.0.2.1"), Mask: net.CIDRMask(0, 32)}, true},
		{"v6", net.IPNet{IP: net.ParseIP("2001:db8::1"), Mask: net.CIDRMask(64, 128)}, true},
		{"v6 default mask", net.IPNet{IP: net.ParseIP("2001:db8::1"), Mask: net.CIDRMask(0, 128)}, true},
		{"mapped IPv4 with IPv6 mask", net.IPNet{IP: net.ParseIP("::ffff:192.0.2.1"), Mask: net.CIDRMask(120, 128)}, true},
		{"mapped IPv4 mask outside mapped range", net.IPNet{IP: net.ParseIP("::ffff:192.0.2.1"), Mask: net.CIDRMask(80, 128)}, false},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			err := validateNetworkIPs(&cnicurrent.Result{IPs: []*cnicurrent.IPConfig{{Address: tc.addr}}})
			if (err == nil) != tc.valid {
				t.Fatalf("valid=%v err=%v", tc.valid, err)
			}
		})
	}
}

func TestCNIAddressJSONFamilyConsistency(t *testing.T) {
	for _, tc := range []struct {
		address string
		valid   bool
	}{
		{"192.0.2.1/24", true},
		{"2001:db8::1/64", true},
		{"::ffff:192.0.2.1/120", true},
		{"::ffff:192.0.2.1/128", true},
		{"::ffff:192.0.2.1/96", true},
		{"::ffff:192.0.2.1/95", false},
	} {
		t.Run(tc.address, func(t *testing.T) {
			var result cnicurrent.Result
			data, err := json.Marshal(map[string]any{"cniVersion": "1.0.0", "ips": []any{map[string]string{"address": tc.address}}})
			if err != nil {
				t.Fatal(err)
			}
			if err := json.Unmarshal(data, &result); err != nil {
				t.Fatal(err)
			}
			err = validateNetworkIPs(&result)
			if (err == nil) != tc.valid {
				t.Fatalf("valid=%v err=%v", tc.valid, err)
			}
		})
	}
}

func TestNetworkMissingAddressCleansUp(t *testing.T) {
	for _, fail := range []bool{false, true} {
		t.Run(map[bool]string{false: "teardown succeeds", true: "teardown fails"}[fail], func(t *testing.T) {
			var result cnicurrent.Result
			if err := json.Unmarshal([]byte(`{"cniVersion":"1.0.0","ips":[{}]}`), &result); err != nil {
				t.Fatal(err)
			}
			mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
			mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
			mock.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
			mock.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
			mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: &result}}, nil)
			var teardownErr error
			if fail {
				teardownErr = errors.New("cleanup failed")
			}
			mock.EXPECT().TearDownPodWithContext(gomock.Any(), gomock.Any()).Return(teardownErr).Times(1)
			s := &Server{hostportManager: hostport.NewNoopHostportManager()}
			if err := s.config.SetCNIPlugin(mock); err != nil {
				t.Fatal(err)
			}
			sb := &sandbox.Sandbox{}
			if err := sb.NetNsJoin("test-jail"); err != nil {
				t.Fatal(err)
			}
			_, _, err := s.networkStart(context.Background(), sb)
			if err == nil || !strings.Contains(err.Error(), "invalid IP address or mask") {
				t.Fatalf("status error %v", err)
			}
			if sb.NetworkStopped() == fail {
				t.Fatalf("NetworkStopped=%v after teardown failure=%v", sb.NetworkStopped(), fail)
			}
		})
	}
}

func TestGetSandboxIPsRejectsMissingAddress(t *testing.T) {
	var result cnicurrent.Result
	if err := json.Unmarshal([]byte(`{"cniVersion":"1.0.0","ips":[{}]}`), &result); err != nil {
		t.Fatal(err)
	}
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test")
	mock.EXPECT().GetPodNetworkStatus(gomock.Any()).Return([]ocicni.NetResult{{Result: &result}}, nil)
	s := &Server{}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	_, err := s.getSandboxIPs(context.Background(), &sandbox.Sandbox{})
	if err == nil || !strings.Contains(err.Error(), "invalid IP address or mask") {
		t.Fatalf("status error %v", err)
	}
}

func TestGetSandboxIPsMappedAddressUsesIPv4(t *testing.T) {
	var result cnicurrent.Result
	if err := json.Unmarshal([]byte(`{"cniVersion":"1.0.0","ips":[{"address":"::ffff:192.0.2.1/120"}]}`), &result); err != nil {
		t.Fatal(err)
	}
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test")
	mock.EXPECT().GetPodNetworkStatus(gomock.Any()).Return([]ocicni.NetResult{{Result: &result}}, nil)
	s := &Server{}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	ips, err := s.getSandboxIPs(context.Background(), &sandbox.Sandbox{})
	if err != nil || len(ips) != 1 || ips[0] != "192.0.2.1" {
		t.Fatalf("ips=%v err=%v", ips, err)
	}
}

type addressCaptureHostport struct{ ips []string }

func (h *addressCaptureHostport) Add(_, _, ip string, _ []*hostport.PortMapping) error {
	h.ips = append(h.ips, ip)
	return nil
}
func (h *addressCaptureHostport) Remove(_ string, _ []*hostport.PortMapping) error { return nil }

func TestNetworkMappedAddressUsesIPv4HostportFamily(t *testing.T) {
	var result cnicurrent.Result
	const data = `{"cniVersion":"1.0.0","ips":[{"address":"::ffff:192.0.2.1/120"},{"address":"192.0.2.2/24"},{"address":"2001:db8::1/64"}]}`
	if err := json.Unmarshal([]byte(data), &result); err != nil {
		t.Fatal(err)
	}
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
	mock.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
	mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: &result}}, nil)
	hp := &addressCaptureHostport{}
	s := &Server{hostportManager: hp}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	sb := &sandbox.Sandbox{}
	if err := sb.NetNsJoin("test-jail"); err != nil {
		t.Fatal(err)
	}
	sb.SetPortMappings([]*hostport.PortMapping{{HostPort: 8080, ContainerPort: 80}})
	ips, _, err := s.networkStart(context.Background(), sb)
	if err != nil {
		t.Fatal(err)
	}
	if len(ips) != 3 || ips[0] != "192.0.2.1" || ips[1] != "192.0.2.2" || ips[2] != "2001:db8::1" {
		t.Fatalf("pod IPs = %v", ips)
	}
	if len(hp.ips) != 2 || hp.ips[0] != "192.0.2.1" || hp.ips[1] != "2001:db8::1" {
		t.Fatalf("hostport IPs = %v", hp.ips)
	}
}

func TestNetworkMalformedLaterAddressHasNoHostportEffects(t *testing.T) {
	var result cnicurrent.Result
	if err := json.Unmarshal([]byte(`{"cniVersion":"1.0.0","ips":[{"address":"192.0.2.5/24"},{}]}`), &result); err != nil {
		t.Fatal(err)
	}
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
	mock.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
	mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: &result}}, nil)
	mock.EXPECT().TearDownPodWithContext(gomock.Any(), gomock.Any()).Return(nil).Times(1)
	hp := &addressCaptureHostport{}
	s := &Server{hostportManager: hp}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	sb := &sandbox.Sandbox{}
	if err := sb.NetNsJoin("test-jail"); err != nil {
		t.Fatal(err)
	}
	sb.SetPortMappings([]*hostport.PortMapping{{HostPort: 8080, ContainerPort: 80}})
	if _, _, err := s.networkStart(context.Background(), sb); err == nil || !strings.Contains(err.Error(), "invalid IP address or mask") {
		t.Fatalf("error=%v", err)
	}
	if len(hp.ips) != 0 {
		t.Fatalf("hostports were created: %v", hp.ips)
	}
	if !sb.NetworkStopped() {
		t.Fatal("cleanup did not finish")
	}
}
