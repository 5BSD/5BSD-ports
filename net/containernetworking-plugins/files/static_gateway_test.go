package main

import (
	"net"
	"testing"
)

func TestConfiguredAddressGatewayArg(t *testing.T) {
	const config = `{"cniVersion":"1.0.0","name":"x","ipam":{"type":"static","addresses":[{"address":"192.0.2.2/24"},{"address":"2001:db8::2/64"}]}}`
	c, _, err := LoadIPAMConfig([]byte(config), "GATEWAY=192.0.2.1,2001:db8::1")
	if err != nil {
		t.Fatal(err)
	}
	for i, want := range []string{"192.0.2.1", "2001:db8::1"} {
		if !c.Addresses[i].Gateway.Equal(net.ParseIP(want)) {
			t.Fatalf("address %d gateway = %v, want %s", i, c.Addresses[i].Gateway, want)
		}
	}
}

func TestGatewayArgKeepsRuntimeOverride(t *testing.T) {
	const config = `{"cniVersion":"1.0.0","name":"x","ipam":{"type":"static","addresses":[{"address":"invalid"}]},"runtimeConfig":{"ips":["198.51.100.2/24"]}}`
	c, _, err := LoadIPAMConfig([]byte(config), "GATEWAY=192.0.2.1")
	if err != nil {
		t.Fatal(err)
	}
	if len(c.Addresses) != 1 || !c.Addresses[0].Address.IP.Equal(net.ParseIP("198.51.100.2")) || c.Addresses[0].Gateway != nil {
		t.Fatalf("unexpected override: %+v", c.Addresses)
	}
}

func TestInvalidAddressStillRejected(t *testing.T) {
	const config = `{"cniVersion":"1.0.0","name":"x","ipam":{"type":"static","addresses":[{"address":"invalid"}]}}`
	if _, _, err := LoadIPAMConfig([]byte(config), "GATEWAY=192.0.2.1"); err == nil {
		t.Fatal("invalid address accepted")
	}
}

func TestGatewayArgKeepsArgsOverride(t *testing.T) {
	const config = `{"cniVersion":"1.0.0","name":"x","ipam":{"type":"static","addresses":[{"address":"invalid"}]},"args":{"cni":{"ips":["198.51.100.2/24"]}}}`
	c, _, err := LoadIPAMConfig([]byte(config), "GATEWAY=192.0.2.1")
	if err != nil {
		t.Fatal(err)
	}
	if len(c.Addresses) != 1 || !c.Addresses[0].Address.IP.Equal(net.ParseIP("198.51.100.2")) || c.Addresses[0].Gateway != nil {
		t.Fatalf("unexpected override: %+v", c.Addresses)
	}
}
