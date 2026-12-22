--- vendor/github.com/envoyproxy/gateway/internal/xds/translator/globalresources.go.orig
+++ vendor/github.com/envoyproxy/gateway/internal/xds/translator/globalresources.go
@@ -11,6 +11,7 @@
 
 	corev3 "github.com/envoyproxy/go-control-plane/envoy/config/core/v3"
 	tlsv3 "github.com/envoyproxy/go-control-plane/envoy/extensions/transport_sockets/tls/v3"
+	matcherv3 "github.com/envoyproxy/go-control-plane/envoy/type/matcher/v3"
 	resourcev3 "github.com/envoyproxy/go-control-plane/pkg/resource/v3"
 	"github.com/envoyproxy/go-control-plane/pkg/wellknown"
 	proto "google.golang.org/protobuf/proto"
@@ -182,7 +183,14 @@
 	// The rate limit service is a gRPC service. Health check connections are created outside
 	// the connection pool, so they don't get h2 from the HTTP/2 protocol options and fall back
 	// to the ALPN of the TLS context instead. Without it, a gRPC health check fails.
-	tSocket, err := buildEnvoyClientTLSSocket(globalResources.EnvoyClientCertificate, "h2")
+	caPath, serverName := rateLimitClientTLSCACertFilename, ""
+	if t.GlobalRateLimit != nil {
+		if t.GlobalRateLimit.ClientCACertPath != "" {
+			caPath = t.GlobalRateLimit.ClientCACertPath
+		}
+		serverName = t.GlobalRateLimit.ServerName
+	}
+	tSocket, err := buildEnvoyClientTLSSocketWithCA(globalResources.EnvoyClientCertificate, caPath, serverName, "h2")
 	if err != nil {
 		return err
 	}
@@ -202,6 +210,10 @@
 
 // buildEnvoyClientTLSSocket builds the TLS socket for Envoy to connect to the control plane components.
 func buildEnvoyClientTLSSocket(envoyClientCertificate *ir.TLSCertificate, alpnProtocols ...string) (*corev3.TransportSocket, error) {
+	return buildEnvoyClientTLSSocketWithCA(envoyClientCertificate, rateLimitClientTLSCACertFilename, "", alpnProtocols...)
+}
+
+func buildEnvoyClientTLSSocketWithCA(envoyClientCertificate *ir.TLSCertificate, caPath, serverName string, alpnProtocols ...string) (*corev3.TransportSocket, error) {
 	tlsCtx := &tlsv3.UpstreamTlsContext{
 		CommonTlsContext: &tlsv3.CommonTlsContext{
 			AlpnProtocols: alpnProtocols,
@@ -211,7 +223,7 @@
 			ValidationContextType: &tlsv3.CommonTlsContext_ValidationContext{
 				ValidationContext: &tlsv3.CertificateValidationContext{
 					TrustedCa: &corev3.DataSource{
-						Specifier: &corev3.DataSource_Filename{Filename: rateLimitClientTLSCACertFilename},
+						Specifier: &corev3.DataSource_Filename{Filename: caPath},
 					},
 				},
 			},
@@ -224,6 +236,13 @@
 		},
 	}
 
+	if serverName != "" {
+		tlsCtx.Sni = serverName
+		tlsCtx.CommonTlsContext.GetValidationContext().MatchTypedSubjectAltNames = []*tlsv3.SubjectAltNameMatcher{{
+			SanType: tlsv3.SubjectAltNameMatcher_DNS,
+			Matcher: &matcherv3.StringMatcher{MatchPattern: &matcherv3.StringMatcher_Exact{Exact: serverName}},
+		}}
+	}
 	tlsCtxAny, err := anypb.New(tlsCtx)
 	if err != nil {
 		return nil, err
