//go:build freebsd && test

package server

import (
	"context"
	"errors"
	"net"
	"strings"
	"testing"

	cnitypes "github.com/containernetworking/cni/pkg/types"
	cni020 "github.com/containernetworking/cni/pkg/types/020"
	cni040 "github.com/containernetworking/cni/pkg/types/040"
	cnicurrent "github.com/containernetworking/cni/pkg/types/100"
	"github.com/cri-o/cri-o/internal/hostport"
	"github.com/cri-o/cri-o/internal/lib/sandbox"
	ocimock "github.com/cri-o/cri-o/test/mocks/ocicni"
	"github.com/cri-o/ocicni/pkg/ocicni"
	"go.uber.org/mock/gomock"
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
			mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return(tc.status, nil)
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
	mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
	s := &Server{}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	ips, err := s.getSandboxIPs(context.Background(), &sandbox.Sandbox{})
	if err != nil || len(ips) != 1 || ips[0] != "192.0.2.3" {
		t.Fatalf("ips=%v err=%v", ips, err)
	}
}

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
	mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
	s := &Server{}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	_, err := s.getSandboxIPs(context.Background(), &sandbox.Sandbox{})
	if err == nil || !strings.Contains(err.Error(), "nil IP entry") {
		t.Fatalf("unexpected error: %v", err)
	}
}

func TestCNIResultPrevalidationVersions(t *testing.T) {
	cases := []struct {
		name      string
		result    cnitypes.Result
		wantError bool
	}{
		{"legacy 0.2", &cni020.Result{CNIVersion: "0.2.0"}, false},
		{"legacy 0.4", &cni040.Result{CNIVersion: "0.4.0"}, false},
		{"current 1.0", &cnicurrent.Result{CNIVersion: "1.0.0"}, false},
		{"current 1.1", &cnicurrent.Result{CNIVersion: "1.1.0"}, false},
		{"nil legacy interface", &cni040.Result{CNIVersion: "0.4.0", Interfaces: []*cni040.Interface{nil}}, true},
		{"nil legacy IP", &cni040.Result{CNIVersion: "0.4.0", IPs: []*cni040.IPConfig{nil}}, true},
		{"wrong legacy type/version", &cni040.Result{CNIVersion: "1.0.0"}, true},
		{"wrong current type/version", &cnicurrent.Result{CNIVersion: "0.4.0"}, true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			err := validateCNIInput(tc.result)
			if (err != nil) != tc.wantError {
				t.Fatalf("prevalidation error = %v", err)
			}
			if !tc.wantError {
				_, err = cnicurrent.GetResult(tc.result)
				if err != nil {
					t.Fatalf("conversion error = %v", err)
				}
			}
		})
	}
}

func TestNetworkLegacyNilIPFailsBeforeConversionAndCleansUp(t *testing.T) {
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
	mock.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
	result := &cni040.Result{CNIVersion: "0.4.0", IPs: []*cni040.IPConfig{nil}}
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

func TestGetSandboxIPsForwardsCancellation(t *testing.T) {
	mock := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	mock.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	mock.EXPECT().GetDefaultNetworkName().Return("test")
	mock.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).DoAndReturn(func(ctx context.Context, _ ocicni.PodNetwork) ([]ocicni.NetResult, error) {
		return nil, ctx.Err()
	})
	s := &Server{}
	if err := s.config.SetCNIPlugin(mock); err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	_, err := s.getSandboxIPs(ctx, &sandbox.Sandbox{})
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("expected cancellation, got %v", err)
	}
}
