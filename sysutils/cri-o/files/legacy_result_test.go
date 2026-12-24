//go:build freebsd && test

package server

import (
	"context"
	"errors"
	cnitypes "github.com/containernetworking/cni/pkg/types"
	cniv02 "github.com/containernetworking/cni/pkg/types/020"
	cnilegacy "github.com/containernetworking/cni/pkg/types/040"
	cnicurrent "github.com/containernetworking/cni/pkg/types/100"
	"github.com/cri-o/cri-o/internal/hostport"
	"github.com/cri-o/cri-o/internal/lib/sandbox"
	ocimock "github.com/cri-o/cri-o/test/mocks/ocicni"
	"github.com/cri-o/ocicni/pkg/ocicni"
	"go.uber.org/mock/gomock"
	"io"
	"net"
	"strings"
	"testing"
)

func TestLegacyMalformedNetworkResults(t *testing.T) {
	for _, tc := range []struct {
		name   string
		result *cnilegacy.Result
		want   string
	}{
		{"nil IP", &cnilegacy.Result{CNIVersion: "0.4.0", IPs: []*cnilegacy.IPConfig{nil}}, "nil IP entry"},
		{"wrong version", &cnilegacy.Result{CNIVersion: "1.0.0"}, "invalid CNI 0.4 result version"},
		{"nil interface", &cnilegacy.Result{CNIVersion: "0.4.0", Interfaces: []*cnilegacy.Interface{nil}}, "nil interface entry"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
			mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
			mock.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
			mock.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
			mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: tc.result}}, nil)
			mock.EXPECT().GetPodNetworkStatus(gomock.Any()).Return([]ocicni.NetResult{{Result: tc.result}}, nil)
			mock.EXPECT().TearDownPodWithContext(gomock.Any(), gomock.Any()).Return(nil).Times(1)
			s := &Server{hostportManager: hostport.NewNoopHostportManager()}
			if e := s.config.SetCNIPlugin(mock); e != nil {
				t.Fatal(e)
			}
			sb := &sandbox.Sandbox{}
			if e := sb.NetNsJoin("test-jail"); e != nil {
				t.Fatal(e)
			}
			if _, _, e := s.networkStart(context.Background(), sb); e == nil || !strings.Contains(e.Error(), tc.want) {
				t.Fatalf("networkStart: %v", e)
			}
			if !sb.NetworkStopped() {
				t.Fatal("cleanup failed")
			}
			if _, e := s.getSandboxIPs(context.Background(), sb); e == nil || !strings.Contains(e.Error(), tc.want) {
				t.Fatalf("getSandboxIPs: %v", e)
			}
		})
	}
}
func TestLegacyValidConversion(t *testing.T) {
	ip, n, _ := net.ParseCIDR("192.0.2.3/24")
	n.IP = ip
	r, e := convertNetworkResult(&cnilegacy.Result{CNIVersion: "0.4.0", IPs: []*cnilegacy.IPConfig{{Address: *n}}, Interfaces: []*cnilegacy.Interface{{Name: "epair0b"}}})
	if e != nil || len(r.IPs) != 1 || !r.IPs[0].Address.IP.Equal(ip) || len(r.Interfaces) != 1 || r.Interfaces[0].Name != "epair0b" {
		t.Fatalf("result=%+v err=%v", r, e)
	}
}

func TestCNIConcreteResultVersions(t *testing.T) {
	for _, tc := range []struct {
		name string
		r    cnitypes.Result
		ok   bool
	}{
		{"0.1", &cniv02.Result{CNIVersion: "0.1.0"}, true}, {"0.2", &cniv02.Result{CNIVersion: "0.2.0"}, true}, {"0.2 empty", &cniv02.Result{}, true}, {"0.2 wrong", &cniv02.Result{CNIVersion: "1.0.0"}, false},
		{"0.3", &cnilegacy.Result{CNIVersion: "0.3.0"}, true}, {"0.3.1", &cnilegacy.Result{CNIVersion: "0.3.1"}, true}, {"0.4", &cnilegacy.Result{CNIVersion: "0.4.0"}, true}, {"0.4 empty", &cnilegacy.Result{}, true}, {"0.4 wrong", &cnilegacy.Result{CNIVersion: "1.0.0"}, false},
		{"1.0", &cnicurrent.Result{CNIVersion: "1.0.0"}, true}, {"1.1", &cnicurrent.Result{CNIVersion: "1.1.0"}, true}, {"1.1 empty", &cnicurrent.Result{}, true}, {"1.x wrong", &cnicurrent.Result{CNIVersion: "0.4.0"}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			_, err := convertNetworkResult(tc.r)
			if (err == nil) != tc.ok {
				t.Fatalf("err=%v want success=%v", err, tc.ok)
			}
		})
	}
}

type customResult struct{ err error }

func (*customResult) Version() string { return "custom" }
func (c *customResult) GetAsVersion(string) (cnitypes.Result, error) {
	if c.err != nil {
		return nil, c.err
	}
	return &cnicurrent.Result{CNIVersion: "1.1.0"}, nil
}
func (*customResult) Print() error            { return nil }
func (*customResult) PrintTo(io.Writer) error { return nil }
func TestCustomCNIResultHandling(t *testing.T) {
	if _, err := convertNetworkResult(&customResult{}); err != nil {
		t.Fatal(err)
	}
	sentinel := errors.New("custom conversion failed")
	if _, err := convertNetworkResult(&customResult{err: sentinel}); !errors.Is(err, sentinel) {
		t.Fatalf("got %v", err)
	}
	var custom *customResult
	if !missingCNIResult(custom) {
		t.Fatal("typed nil not detected")
	}
}
func TestLegacyMalformedCleanupCanRetry(t *testing.T) {
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
	mock.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
	result := &cnilegacy.Result{CNIVersion: "0.4.0", IPs: []*cnilegacy.IPConfig{nil}}
	mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
	gomock.InOrder(mock.EXPECT().TearDownPodWithContext(gomock.Any(), gomock.Any()).Return(errors.New("injected DEL failure")), mock.EXPECT().TearDownPodWithContext(gomock.Any(), gomock.Any()).Return(nil))
	s := &Server{hostportManager: hostport.NewNoopHostportManager()}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	sb := &sandbox.Sandbox{}
	if err := sb.NetNsJoin("test-jail"); err != nil {
		t.Fatal(err)
	}
	if _, _, err := s.networkStart(context.Background(), sb); err == nil || !strings.Contains(err.Error(), "nil IP entry") {
		t.Fatalf("start: %v", err)
	}
	if sb.NetworkStopped() {
		t.Fatal("failed DEL marked stopped")
	}
	if err := s.networkStop(context.Background(), sb); err != nil {
		t.Fatalf("retry: %v", err)
	}
	if !sb.NetworkStopped() {
		t.Fatal("successful retry not marked stopped")
	}
}
