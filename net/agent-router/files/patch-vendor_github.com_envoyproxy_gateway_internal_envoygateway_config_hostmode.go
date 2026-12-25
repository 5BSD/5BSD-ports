--- /dev/null
+++ vendor/github.com/envoyproxy/gateway/internal/envoygateway/config/hostmode.go
@@ -0,0 +1,189 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package config
+
+import (
+	"fmt"
+	"net"
+	"net/netip"
+	"strconv"
+	"time"
+)
+
+// Host-mode settings are read from the controller's environment, once, when
+// the server configuration is created.  They apply only when the controller
+// runs with the host infrastructure provider; Kubernetes deployments keep the
+// upstream listeners.
+const (
+	// HostXDSAddressEnv selects the address of the xDS server the managed
+	// Envoy proxies connect to.
+	HostXDSAddressEnv = "ENVOY_GATEWAY_HOST_XDS_ADDRESS"
+	// HostMetricsAddressEnv selects the address of the controller's
+	// Prometheus metrics endpoint.
+	HostMetricsAddressEnv = "ENVOY_GATEWAY_HOST_METRICS_ADDRESS"
+	// HostHealthPortEnv selects the loopback port of the controller's health
+	// probes.
+	HostHealthPortEnv = "ENVOY_GATEWAY_HOST_HEALTH_PORT"
+	// HostRateLimitXDSPortEnv selects the loopback port of the xDS server
+	// that configures the managed rate-limit service.
+	HostRateLimitXDSPortEnv = "ENVOY_GATEWAY_HOST_RATELIMIT_XDS_PORT"
+	// HostRateLimitHTTPPortEnv selects the loopback port of the managed
+	// rate-limit service's HTTP (health check and JSON) listener.
+	HostRateLimitHTTPPortEnv = "ENVOY_GATEWAY_HOST_RATELIMIT_HTTP_PORT"
+	// HostRateLimitGRPCPortEnv selects the loopback port of the managed
+	// rate-limit service's gRPC listener.
+	HostRateLimitGRPCPortEnv = "ENVOY_GATEWAY_HOST_RATELIMIT_GRPC_PORT"
+	// HostRateLimitDebugPortEnv, when set, makes the managed rate-limit
+	// service open its debug listener on that loopback port.
+	HostRateLimitDebugPortEnv = "ENVOY_GATEWAY_HOST_RATELIMIT_DEBUG_PORT"
+	// HostRateLimitStopGraceEnv, when set, bounds how long the controller
+	// waits for the managed rate-limit service to finish after SIGTERM
+	// before it sends SIGKILL.
+	HostRateLimitStopGraceEnv = "ENVOY_GATEWAY_HOST_RATELIMIT_STOP_GRACE"
+)
+
+const (
+	// HostLoopbackAddress is the address the managed processes of one host
+	// use to reach each other.
+	HostLoopbackAddress = "127.0.0.1"
+	// hostWildcardAddress is the address upstream binds the xDS server to.
+	hostWildcardAddress = "0.0.0.0"
+
+	// The default rate-limit xDS port is the one a Kubernetes deployment
+	// uses; the two service ports are the ones this host mode has used
+	// since it first managed the service.
+	defaultHostRateLimitXDSPort  = 18001
+	defaultHostRateLimitHTTPPort = 18080
+	defaultHostRateLimitGRPCPort = 18081
+
+	// Upstream's 8081 is a common port for other services of a host, for
+	// example the SPIRE server.  FreeBSD lets 127.0.0.1:8081 be bound next
+	// to another service's *:8081 and then delivers that service's loopback
+	// connections here, so host mode uses a port beside its own others.
+	defaultHostHealthPort = 18082
+)
+
+// HostSettings is the part of the host-mode configuration that the
+// EnvoyGateway configuration file has no field for.
+type HostSettings struct {
+	// XDSAddress is the address the xDS server listens on.
+	XDSAddress string
+	// MetricsAddress is the address the metrics endpoint listens on.
+	MetricsAddress string
+	// HealthPort is the loopback port of the controller's health probes.
+	HealthPort int
+	// RateLimitXDSPort is the loopback port of the rate-limit xDS server.
+	RateLimitXDSPort int
+	// RateLimitHTTPPort is the loopback HTTP port of the managed
+	// rate-limit service.
+	RateLimitHTTPPort int
+	// RateLimitGRPCPort is the loopback gRPC port of the managed
+	// rate-limit service.
+	RateLimitGRPCPort int
+	// RateLimitDebugPort is the loopback port of the managed rate-limit
+	// service's debug listener.  Zero means the service opens none.
+	RateLimitDebugPort int
+	// RateLimitStopGrace is how long a stop waits for the managed
+	// rate-limit service after SIGTERM before it sends SIGKILL.  Zero
+	// means the stop waits for the service to finish without a bound.
+	RateLimitStopGrace time.Duration
+}
+
+// DefaultHostSettings returns the host-mode settings of a controller whose
+// environment selects nothing: every listener on loopback, no rate-limit
+// debug listener and no forced kill.
+func DefaultHostSettings() HostSettings {
+	return HostSettings{
+		XDSAddress:        HostLoopbackAddress,
+		MetricsAddress:    HostLoopbackAddress,
+		HealthPort:        defaultHostHealthPort,
+		RateLimitXDSPort:  defaultHostRateLimitXDSPort,
+		RateLimitHTTPPort: defaultHostRateLimitHTTPPort,
+		RateLimitGRPCPort: defaultHostRateLimitGRPCPort,
+	}
+}
+
+// RateLimitServiceURL is the gRPC endpoint of the managed rate-limit service
+// as the managed Envoy proxies reach it.
+func (h HostSettings) RateLimitServiceURL() string {
+	return "grpc://" + net.JoinHostPort(HostLoopbackAddress, strconv.Itoa(h.RateLimitGRPCPort))
+}
+
+// HostSettingsFromEnvironment returns the host-mode settings selected by the
+// environment that lookup reads (os.LookupEnv in the controller).  A variable
+// that is set must be valid: a mistyped setting is an error, never a silent
+// default.
+func HostSettingsFromEnvironment(lookup func(string) (string, bool)) (HostSettings, error) {
+	settings := DefaultHostSettings()
+
+	if value, ok := lookup(HostXDSAddressEnv); ok {
+		// The managed Envoy proxies are started with 127.0.0.1 as their
+		// xDS server, so the listener has to include that address.
+		if value != HostLoopbackAddress && value != hostWildcardAddress {
+			return HostSettings{}, fmt.Errorf("%s=%q: the xDS address is %s or %s; the managed Envoy proxies connect to %s",
+				HostXDSAddressEnv, value, HostLoopbackAddress, hostWildcardAddress, HostLoopbackAddress)
+		}
+		settings.XDSAddress = value
+	}
+	if value, ok := lookup(HostMetricsAddressEnv); ok {
+		addr, err := netip.ParseAddr(value)
+		if err != nil {
+			return HostSettings{}, fmt.Errorf("%s=%q: not an IP address: %w", HostMetricsAddressEnv, value, err)
+		}
+		settings.MetricsAddress = addr.String()
+	}
+
+	ports := []struct {
+		name     string
+		port     *int
+		optional bool
+	}{
+		{name: HostHealthPortEnv, port: &settings.HealthPort},
+		{name: HostRateLimitXDSPortEnv, port: &settings.RateLimitXDSPort},
+		{name: HostRateLimitHTTPPortEnv, port: &settings.RateLimitHTTPPort},
+		{name: HostRateLimitGRPCPortEnv, port: &settings.RateLimitGRPCPort},
+		{name: HostRateLimitDebugPortEnv, port: &settings.RateLimitDebugPort, optional: true},
+	}
+	used := make(map[int]string, len(ports))
+	for _, p := range ports {
+		if value, ok := lookup(p.name); ok {
+			port, err := strconv.ParseUint(value, 10, 16)
+			if err != nil || port == 0 {
+				return HostSettings{}, fmt.Errorf("%s=%q: not a TCP port number", p.name, value)
+			}
+			*p.port = int(port)
+		}
+		if p.optional && *p.port == 0 {
+			continue
+		}
+		if other, ok := used[*p.port]; ok {
+			return HostSettings{}, fmt.Errorf("%s and %s both select port %d", other, p.name, *p.port)
+		}
+		used[*p.port] = p.name
+	}
+
+	if value, ok := lookup(HostRateLimitStopGraceEnv); ok {
+		grace, err := time.ParseDuration(value)
+		if err != nil {
+			return HostSettings{}, fmt.Errorf("%s=%q: not a duration: %w", HostRateLimitStopGraceEnv, value, err)
+		}
+		if grace <= 0 {
+			return HostSettings{}, fmt.Errorf("%s=%q: the stop grace is positive; leave the variable unset to wait without a bound",
+				HostRateLimitStopGraceEnv, value)
+		}
+		settings.RateLimitStopGrace = grace
+	}
+	return settings, nil
+}
+
+// HostSettings returns the server's host-mode settings, the defaults for a
+// Server that was not made by New.
+func (s *Server) HostSettings() HostSettings {
+	if s == nil || s.Host == nil {
+		return DefaultHostSettings()
+	}
+	return *s.Host
+}
