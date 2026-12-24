//go:build freebsd && test

package server

import (
	"context"
	legacy "github.com/containernetworking/cni/pkg/types/020"
	current "github.com/containernetworking/cni/pkg/types/100"
	"github.com/cri-o/cri-o/internal/hostport"
	"github.com/cri-o/cri-o/internal/lib/sandbox"
	ocimock "github.com/cri-o/cri-o/test/mocks/ocicni"
	"github.com/cri-o/ocicni/pkg/ocicni"
	"go.uber.org/mock/gomock"
	"net"
	"reflect"
	"testing"
)

type recordingHostport struct{ ips []string }

func (r *recordingHostport) Add(_, _, ip string, _ []*hostport.PortMapping) error {
	r.ips = append(r.ips, ip)
	return nil
}
func (r *recordingHostport) Remove(_ string, _ []*hostport.PortMapping) error { return nil }

func TestSandboxIPSelectionRealCalls(t *testing.T) {
	mk := func(s string) *current.IPConfig {
		ip, n, e := net.ParseCIDR(s)
		if e != nil {
			t.Fatal(e)
		}
		n.IP = ip
		return &current.IPConfig{Address: *n}
	}
	result := &current.Result{CNIVersion: "1.0.0", IPs: []*current.IPConfig{mk("127.0.0.1/8"), mk("192.0.2.3/24"), mk("::1/128"), mk("2001:db8::3/64")}}
	expected := []string{"192.0.2.3", "2001:db8::3"}
	t.Run("start", func(t *testing.T) {
		m := ocimock.NewMockCNIPlugin(gomock.NewController(t))
		m.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
		m.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
		m.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
		m.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
		recording := &recordingHostport{}
		s := &Server{hostportManager: recording}
		if e := s.config.SetCNIPlugin(m); e != nil {
			t.Fatal(e)
		}
		sb := &sandbox.Sandbox{}
		if e := sb.NetNsJoin("j"); e != nil {
			t.Fatal(e)
		}
		sb.SetPortMappings([]*hostport.PortMapping{{HostPort: 80, ContainerPort: 80}})
		got, _, err := s.networkStart(context.Background(), sb)
		if err != nil || !reflect.DeepEqual(got, expected) {
			t.Errorf("got %v err %v", got, err)
		}
		if !reflect.DeepEqual(recording.ips, expected) {
			t.Fatalf("hostport targets %v", recording.ips)
		}
	})
	t.Run("restore", func(t *testing.T) {
		m := ocimock.NewMockCNIPlugin(gomock.NewController(t))
		m.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
		m.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
		m.EXPECT().GetPodNetworkStatus(gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
		s := &Server{}
		if e := s.config.SetCNIPlugin(m); e != nil {
			t.Fatal(e)
		}
		got, err := s.getSandboxIPs(context.Background(), &sandbox.Sandbox{})
		if err != nil || !reflect.DeepEqual(got, expected) {
			t.Fatalf("got %v err %v", got, err)
		}
	})
}

func TestSandboxIPsLegacyResult(t *testing.T) {
	_, v4, _ := net.ParseCIDR("192.0.2.3/24")
	v4.IP = net.ParseIP("192.0.2.3")
	_, v6, _ := net.ParseCIDR("2001:db8::3/64")
	v6.IP = net.ParseIP("2001:db8::3")
	result := &legacy.Result{CNIVersion: "0.2.0", IP4: &legacy.IPConfig{IP: *v4}, IP6: &legacy.IPConfig{IP: *v6}}
	m := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	m.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	m.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
	m.EXPECT().GetPodNetworkStatus(gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
	s := &Server{}
	if err := s.config.SetCNIPlugin(m); err != nil {
		t.Fatal(err)
	}
	got, err := s.getSandboxIPs(context.Background(), &sandbox.Sandbox{})
	want := []string{"192.0.2.3", "2001:db8::3"}
	if err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("got %v err %v", got, err)
	}
}

func TestSandboxIPsOnlyLoopback(t *testing.T) {
	_, n, _ := net.ParseCIDR("127.0.0.1/8")
	n.IP = net.ParseIP("127.0.0.1")
	r := &current.Result{CNIVersion: "1.0.0", IPs: []*current.IPConfig{{Address: *n}}}
	m := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	m.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	m.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
	m.EXPECT().GetPodNetworkStatus(gomock.Any()).Return([]ocicni.NetResult{{Result: r}}, nil)
	s := &Server{}
	if e := s.config.SetCNIPlugin(m); e != nil {
		t.Fatal(e)
	}
	got, err := s.getSandboxIPs(context.Background(), &sandbox.Sandbox{})
	if err != nil || len(got) != 0 {
		t.Fatalf("got %v err %v", got, err)
	}
}

func TestSandboxStartOnlyLoopbackHasNoHostport(t *testing.T) {
	_, n, _ := net.ParseCIDR("127.0.0.1/8")
	n.IP = net.ParseIP("127.0.0.1")
	result := &current.Result{CNIVersion: "1.0.0", IPs: []*current.IPConfig{{Address: *n}}}
	m := ocimock.NewMockCNIPlugin(gomock.NewController(t))
	m.EXPECT().StatusWithContext(gomock.Any()).Return(nil)
	m.EXPECT().GetDefaultNetworkName().Return("test").AnyTimes()
	m.EXPECT().SetUpPodWithContext(gomock.Any(), gomock.Any()).Return(nil, nil)
	m.EXPECT().GetPodNetworkStatusWithContext(gomock.Any(), gomock.Any()).Return([]ocicni.NetResult{{Result: result}}, nil)
	recorder := &recordingHostport{}
	s := &Server{hostportManager: recorder}
	if e := s.config.SetCNIPlugin(m); e != nil {
		t.Fatal(e)
	}
	sb := &sandbox.Sandbox{}
	if e := sb.NetNsJoin("j"); e != nil {
		t.Fatal(e)
	}
	sb.SetPortMappings([]*hostport.PortMapping{{HostPort: 80, ContainerPort: 80}})
	got, _, err := s.networkStart(context.Background(), sb)
	if err != nil || len(got) != 0 || len(recorder.ips) != 0 {
		t.Fatalf("IPs %v hostport %v err %v", got, recorder.ips, err)
	}
}
