//go:build freebsd && test

package server

import (
	"context"
	"errors"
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

func TestNetworkEmptyStatusIsErrorAndSetupCleansUp(t *testing.T) {
	for _, tc := range []struct {
		name   string
		status []ocicni.NetResult
	}{
		{"empty", nil}, {"nil result", []ocicni.NetResult{{}}}, {"typed nil", []ocicni.NetResult{{Result: (*cnicurrent.Result)(nil)}}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
			mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
			mock.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
			mock.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
			mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return(tc.status, nil)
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
			if err == nil || !strings.Contains(err.Error(), "contains no result") {
				t.Fatalf("unexpected error: %v", err)
			}
			if !sb.NetworkStopped() {
				t.Fatal("successful cleanup did not mark network stopped")
			}
		})
	}
}

func TestGetSandboxIPsRejectsEmptyStatus(t *testing.T) {
	for _, tc := range []struct {
		name   string
		status []ocicni.NetResult
	}{
		{"empty", nil}, {"nil result", []ocicni.NetResult{{}}}, {"typed nil", []ocicni.NetResult{{Result: (*cnicurrent.Result)(nil)}}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
			mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
			mock.EXPECT().GetDefaultNetworkName().Return("test")
			mock.EXPECT().GetPodNetworkStatus(gomock.Any()).Return(tc.status, nil)
			s := &Server{}
			if err := s.config.SetCNIPlugin(mock); err != nil {
				t.Fatal(err)
			}
			_, err := s.getSandboxIPs(context.Background(), &sandbox.Sandbox{})
			if err == nil || !strings.Contains(err.Error(), "contains no result") {
				t.Fatalf("unexpected error: %v", err)
			}
		})
	}
}

func TestNetworkEmptyStatusTeardownFailureRemainsRetryable(t *testing.T) {
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
	mock.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
	mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
	mock.EXPECT().TearDownPodWithContext(gomock.Any(), gomock.Any()).Return(errors.New("cleanup failed")).Times(1)
	s := &Server{hostportManager: hostport.NewNoopHostportManager()}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	sb := &sandbox.Sandbox{}
	if err := sb.NetNsJoin("test-jail"); err != nil {
		t.Fatal(err)
	}
	_, _, err := s.networkStart(context.Background(), sb)
	if err == nil || !strings.Contains(err.Error(), "contains no result") {
		t.Fatalf("original status error missing: %v", err)
	}
	if sb.NetworkStopped() {
		t.Fatal("failed teardown must remain retryable")
	}
}

func TestGetSandboxIPsValidStatus(t *testing.T) {
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test")
	_, ipnet, err := net.ParseCIDR("192.0.2.3/24")
	if err != nil {
		t.Fatal(err)
	}
	ipnet.IP = net.ParseIP("192.0.2.3")
	result := &cnicurrent.Result{CNIVersion: "1.0.0", IPs: []*cnicurrent.IPConfig{{Address: *ipnet}}}
	mock.EXPECT().GetPodNetworkStatus(gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
	s := &Server{}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	ips, err := s.getSandboxIPs(context.Background(), &sandbox.Sandbox{})
	if err != nil || len(ips) != 1 || ips[0] != "192.0.2.3" {
		t.Fatalf("ips=%v err=%v", ips, err)
	}
}
