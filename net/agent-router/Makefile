PORTNAME=	agent-router
DISTVERSIONPREFIX=	v
DISTVERSION=	1.3.0
CATEGORIES=	net

MAINTAINER=	kory@5bsd.org
COMMENT=	OpenAI-compatible AI model and MCP gateway
WWW=		https://theagentrouter.ai/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.27,modules
USE_RC_SUBR=	agent_router
USE_GITHUB=	yes
GH_ACCOUNT=	theagentrouter
GH_PROJECT=	agent-router
GO_MODULE=	github.com/envoyproxy/ai-gateway
GO_TARGET=	./cmd/aigw
GO_LDFLAGS=	-X github.com/envoyproxy/ai-gateway/internal/version.version=${DISTVERSIONPREFIX}${DISTVERSION}-0-g5bsd \
		-X main.envoyBinaryPath=${LOCALBASE}/bin/envoy \
		-X github.com/envoyproxy/gateway/internal/infrastructure/host.rateLimitBinaryPath=${LOCALBASE}/bin/envoy-ratelimit
RUN_DEPENDS=	envoy>=1.40.2:www/envoy \
		envoy-ratelimit>=1.4.1.20261121:net/envoy-ratelimit
SUB_FILES=	pkg-message agent-router-service agent-router-environment config.yaml
SUB_LIST=	DISTVERSION=${DISTVERSION} AGENT_ROUTER_USER=${USERS}

USERS=		agent_router
GROUPS=		agent_router

PORTDOCS=	README.5BSD
OPTIONS_DEFINE=	DOCS

post-install:
	@${MKDIR} ${STAGEDIR}${ETCDIR} ${STAGEDIR}${PREFIX}/libexec
	@${MKDIR} ${STAGEDIR}/var/db/agent-router
	${INSTALL_SCRIPT} ${WRKDIR}/agent-router-service ${STAGEDIR}${PREFIX}/libexec/
	${INSTALL_DATA} ${WRKDIR}/config.yaml ${STAGEDIR}${ETCDIR}/config.yaml.sample
	${INSTALL_DATA} ${WRKDIR}/agent-router-environment ${STAGEDIR}${ETCDIR}/environment.sample

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${.CURDIR}/README.5BSD ${STAGEDIR}${DOCSDIR}

PLIST_FILES=	bin/aigw libexec/agent-router-service

.include <bsd.port.mk>
