--- vendor/github.com/envoyproxy/gateway/internal/envoygateway/config/hostmode_test.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/envoygateway/config/hostmode_test.go
@@ -0,0 +1,206 @@
+// Copyright Envoy Gateway Authors
+// SPDX-License-Identifier: Apache-2.0
+// The full text of the Apache license is available in the LICENSE file at
+// the root of the repo.
+
+package config
+
+import (
+	"testing"
+	"time"
+
+	"github.com/stretchr/testify/require"
+
+	egv1a1 "github.com/envoyproxy/gateway/api/v1alpha1"
+)
+
+func hostEnvironment(env map[string]string) func(string) (string, bool) {
+	return func(name string) (string, bool) {
+		value, ok := env[name]
+		return value, ok
+	}
+}
+
+func TestHostSettingsFromEnvironment(t *testing.T) {
+	tests := []struct {
+		name string
+		env  map[string]string
+		want HostSettings
+	}{
+		{
+			name: "nothing set keeps every listener on loopback",
+			want: HostSettings{
+				XDSAddress:         "127.0.0.1",
+				MetricsAddress:     "127.0.0.1",
+				HealthPort:         18082,
+				RateLimitXDSPort:   18001,
+				RateLimitHTTPPort:  18080,
+				RateLimitGRPCPort:  18081,
+				RateLimitStopGrace: 30 * time.Second,
+			},
+		},
+		{
+			name: "everything set",
+			env: map[string]string{
+				HostXDSAddressEnv:         "0.0.0.0",
+				HostMetricsAddressEnv:     "::1",
+				HostHealthPortEnv:         "28003",
+				HostRateLimitXDSPortEnv:   "28001",
+				HostRateLimitHTTPPortEnv:  "28080",
+				HostRateLimitGRPCPortEnv:  "28081",
+				HostRateLimitDebugPortEnv: "28082",
+				HostRateLimitStopGraceEnv: "90s",
+			},
+			want: HostSettings{
+				XDSAddress:         "0.0.0.0",
+				MetricsAddress:     "::1",
+				HealthPort:         28003,
+				RateLimitXDSPort:   28001,
+				RateLimitHTTPPort:  28080,
+				RateLimitGRPCPort:  28081,
+				RateLimitDebugPort: 28082,
+				RateLimitStopGrace: 90 * time.Second,
+			},
+		},
+		{
+			name: "variables of other programs are not read",
+			env: map[string]string{
+				"ENVOY_GATEWAY_HOST_RATELIMIT_PORT": "1",
+				"DEBUG_PORT":                        "6070",
+			},
+			want: DefaultHostSettings(),
+		},
+	}
+	for _, tc := range tests {
+		t.Run(tc.name, func(t *testing.T) {
+			got, err := HostSettingsFromEnvironment(hostEnvironment(tc.env))
+			require.NoError(t, err)
+			require.Equal(t, tc.want, got)
+		})
+	}
+}
+
+func TestHostSettingsFromEnvironmentRefusals(t *testing.T) {
+	tests := []struct {
+		name string
+		env  map[string]string
+		// variable is the setting the error has to name.
+		variable string
+	}{
+		{
+			name:     "xDS address the managed proxies cannot reach",
+			env:      map[string]string{HostXDSAddressEnv: "192.0.2.1"},
+			variable: HostXDSAddressEnv,
+		},
+		{
+			name:     "empty xDS address",
+			env:      map[string]string{HostXDSAddressEnv: ""},
+			variable: HostXDSAddressEnv,
+		},
+		{
+			name:     "metrics address that is a name",
+			env:      map[string]string{HostMetricsAddressEnv: "localhost"},
+			variable: HostMetricsAddressEnv,
+		},
+		{
+			name:     "port zero",
+			env:      map[string]string{HostRateLimitHTTPPortEnv: "0"},
+			variable: HostRateLimitHTTPPortEnv,
+		},
+		{
+			name:     "port out of range",
+			env:      map[string]string{HostRateLimitGRPCPortEnv: "65536"},
+			variable: HostRateLimitGRPCPortEnv,
+		},
+		{
+			name:     "port that is not a number",
+			env:      map[string]string{HostRateLimitXDSPortEnv: "xds"},
+			variable: HostRateLimitXDSPortEnv,
+		},
+		{
+			name:     "empty debug port",
+			env:      map[string]string{HostRateLimitDebugPortEnv: ""},
+			variable: HostRateLimitDebugPortEnv,
+		},
+		{
+			name: "one port for two listeners",
+			env: map[string]string{
+				HostRateLimitHTTPPortEnv: "28080",
+				HostRateLimitGRPCPortEnv: "28080",
+			},
+			variable: HostRateLimitGRPCPortEnv,
+		},
+		{
+			name:     "debug port on a default port",
+			env:      map[string]string{HostRateLimitDebugPortEnv: "18081"},
+			variable: HostRateLimitDebugPortEnv,
+		},
+		{
+			name:     "health port on a rate-limit port",
+			env:      map[string]string{HostHealthPortEnv: "18080"},
+			variable: HostHealthPortEnv,
+		},
+		{
+			name:     "stop grace without a unit",
+			env:      map[string]string{HostRateLimitStopGraceEnv: "90"},
+			variable: HostRateLimitStopGraceEnv,
+		},
+		{
+			name:     "zero stop grace",
+			env:      map[string]string{HostRateLimitStopGraceEnv: "0s"},
+			variable: HostRateLimitStopGraceEnv,
+		},
+		{
+			name:     "negative stop grace",
+			env:      map[string]string{HostRateLimitStopGraceEnv: "-1s"},
+			variable: HostRateLimitStopGraceEnv,
+		},
+	}
+	for _, tc := range tests {
+		t.Run(tc.name, func(t *testing.T) {
+			_, err := HostSettingsFromEnvironment(hostEnvironment(tc.env))
+			require.ErrorContains(t, err, tc.variable)
+		})
+	}
+}
+
+func TestRateLimitServiceURL(t *testing.T) {
+	require.Equal(t, "grpc://127.0.0.1:18081", DefaultHostSettings().RateLimitServiceURL())
+	require.Equal(t, "grpc://127.0.0.1:28081", HostSettings{RateLimitGRPCPort: 28081}.RateLimitServiceURL())
+}
+
+// The environment is the host infrastructure provider's: every other deployment
+// starts whatever the variables say.
+func TestLoadHostSettings(t *testing.T) {
+	host := &egv1a1.EnvoyGateway{EnvoyGatewaySpec: egv1a1.EnvoyGatewaySpec{
+		Provider: &egv1a1.EnvoyGatewayProvider{
+			Type: egv1a1.ProviderTypeCustom,
+			Custom: &egv1a1.EnvoyGatewayCustomProvider{
+				Infrastructure: &egv1a1.EnvoyGatewayInfrastructureProvider{
+					Type: egv1a1.InfrastructureProviderTypeHost,
+					Host: &egv1a1.EnvoyGatewayHostInfrastructureProvider{},
+				},
+			},
+		},
+	}}
+	valid := hostEnvironment(map[string]string{HostRateLimitGRPCPortEnv: "28081"})
+	invalid := hostEnvironment(map[string]string{HostRateLimitGRPCPortEnv: "grpc"})
+
+	settings, err := LoadHostSettings(host, valid)
+	require.NoError(t, err)
+	require.Equal(t, 28081, settings.RateLimitGRPCPort)
+	_, err = LoadHostSettings(host, invalid)
+	require.ErrorContains(t, err, HostRateLimitGRPCPortEnv)
+
+	for _, lookup := range []func(string) (string, bool){valid, invalid} {
+		settings, err = LoadHostSettings(egv1a1.DefaultEnvoyGateway(), lookup)
+		require.NoError(t, err)
+		require.Equal(t, DefaultHostSettings(), *settings)
+	}
+}
+
+func TestHostSettingsDefaults(t *testing.T) {
+	var unset *Server
+	require.Equal(t, DefaultHostSettings(), unset.HostSettings())
+	require.Equal(t, DefaultHostSettings(), (&Server{}).HostSettings())
+}
