PORTNAME=	envoy-gateway
DISTVERSIONPREFIX=	v
DISTVERSION=	1.10.1
CATEGORIES=	net

MAINTAINER=	kory@5bsd.org
COMMENT=	Manage Envoy Proxy as a Kubernetes or standalone gateway
WWW=		https://gateway.envoyproxy.io/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.27,modules
USE_RC_SUBR=	envoy_gateway
USE_GITHUB=	yes
GH_ACCOUNT=	envoyproxy
GH_PROJECT=	gateway
GO_MODULE=	github.com/envoyproxy/gateway
GO_TARGET=	./cmd/envoy-gateway ./cmd/egctl
GO_LDFLAGS=	-X github.com/envoyproxy/gateway/internal/cmd/version.envoyGatewayVersion=${DISTVERSION} \
		-X github.com/envoyproxy/gateway/internal/cmd/version.gitCommitID=source-archive \
		-X github.com/envoyproxy/gateway/internal/infrastructure/host.envoyBinaryPath=${LOCALBASE}/bin/envoy \
		-X github.com/envoyproxy/gateway/internal/infrastructure/host.rateLimitBinaryPath=${LOCALBASE}/bin/envoy-ratelimit
RUN_DEPENDS=	envoy>=1.40.2:www/envoy \
		envoy-ratelimit>=1.4.1.20261121:net/envoy-ratelimit

SUB_FILES=	pkg-message standalone.yaml
SUB_LIST=	PREFIX=${PREFIX} DISTVERSION=${DISTVERSION} \
		ENVOY_GATEWAY_USER=${USERS}

USERS=		envoy_gateway
GROUPS=		envoy_gateway

PORTEXAMPLES=	quickstart.yaml
PORTDOCS=	README.5BSD
OPTIONS_DEFINE=	DOCS EXAMPLES

PLIST_FILES=	bin/envoy-gateway bin/egctl \
		"@sample etc/envoy-gateway/standalone.yaml.sample" \
		"@dir etc/envoy-gateway/resources"

post-install:
	@${MKDIR} ${STAGEDIR}${ETCDIR}/resources
	@${MKDIR} ${STAGEDIR}/var/db/envoy-gateway
	${INSTALL_DATA} ${WRKDIR}/standalone.yaml ${STAGEDIR}${ETCDIR}/standalone.yaml.sample

post-install-EXAMPLES-on:
	@${MKDIR} ${STAGEDIR}${EXAMPLESDIR}
	${INSTALL_DATA} ${WRKSRC}/examples/standalone/quickstart.yaml ${STAGEDIR}${EXAMPLESDIR}

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${.CURDIR}/README.5BSD ${STAGEDIR}${DOCSDIR}

.include <bsd.port.mk>
