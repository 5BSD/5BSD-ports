//go:build freebsd && test

package server

import (
	"context"
	cnicurrent "github.com/containernetworking/cni/pkg/types/100"
	"github.com/cri-o/cri-o/internal/hostport"
	"github.com/cri-o/cri-o/internal/lib/sandbox"
	ocimock "github.com/cri-o/cri-o/test/mocks/ocicni"
	"github.com/cri-o/ocicni/pkg/ocicni"
	"go.uber.org/mock/gomock"
	"net"
	"strings"
	"testing"
)

func TestNetworkNilIPResultIsErrorAndCleansUp(t *testing.T) {
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
	mock.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
	result := &cnicurrent.Result{CNIVersion: "1.1.0", IPs: []*cnicurrent.IPConfig{nil}}
	mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
	mock.EXPECT().TearDownPodWithContext(gomock.Any(), gomock.Any()).Return(nil).Times(1)
	s := &Server{hostportManager: hostport.NewNoopHostportManager()}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	sb := &sandbox.Sandbox{}
	if err := sb.NetNsJoin("test-jail"); err != nil {
		t.Fatal(err)
	}
	_, _, err := s.networkStart(context.Background(), sb)
	if err == nil || !strings.Contains(err.Error(), "nil IP entry") {
		t.Fatalf("unexpected error: %v", err)
	}
	if !sb.NetworkStopped() {
		t.Fatal("network cleanup not completed")
	}
}

func TestGetSandboxIPsRejectsNilIPResult(t *testing.T) {
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test")
	result := &cnicurrent.Result{CNIVersion: "1.1.0", IPs: []*cnicurrent.IPConfig{nil}}
	mock.EXPECT().GetPodNetworkStatus(gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
	s := &Server{}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	_, err := s.getSandboxIPs(context.Background(), &sandbox.Sandbox{})
	if err == nil || !strings.Contains(err.Error(), "nil IP entry") {
		t.Fatalf("unexpected error: %v", err)
	}
}

type nilIPHostportRecorder struct{ calls int }

func (r *nilIPHostportRecorder) Add(_, _, _ string, _ []*hostport.PortMapping) error {
	r.calls++
	return nil
}
func (r *nilIPHostportRecorder) Remove(_ string, _ []*hostport.PortMapping) error { return nil }
func TestNetworkNilIPAfterValidDoesNotMapHostport(t *testing.T) {
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
	mock.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
	ip, n, _ := net.ParseCIDR("192.0.2.3/24")
	n.IP = ip
	result := &cnicurrent.Result{CNIVersion: "1.0.0", IPs: []*cnicurrent.IPConfig{{Address: *n}, nil}}
	mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
	mock.EXPECT().TearDownPodWithContext(gomock.Any(), gomock.Any()).Return(nil)
	recorder := &nilIPHostportRecorder{}
	s := &Server{hostportManager: recorder}
	if e := s.config.SetCNIPlugin(mock); e != nil {
		t.Fatal(e)
	}
	sb := &sandbox.Sandbox{}
	if e := sb.NetNsJoin("test-jail"); e != nil {
		t.Fatal(e)
	}
	sb.SetPortMappings([]*hostport.PortMapping{{HostPort: 80, ContainerPort: 80}})
	_, _, err := s.networkStart(context.Background(), sb)
	if err == nil || !strings.Contains(err.Error(), "nil IP entry") || recorder.calls != 0 {
		t.Fatalf("err=%v hostport calls=%d", err, recorder.calls)
	}
}
