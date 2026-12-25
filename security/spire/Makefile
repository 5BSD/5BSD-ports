PORTNAME=	spire
DISTVERSIONPREFIX=	v
DISTVERSION=	1.15.4
PORTREVISION=	3
CATEGORIES=	security

MAINTAINER=	kory@5bsd.org
COMMENT=	SPIFFE Runtime Environment identity server, agent and OIDC provider
WWW=		https://spiffe.io/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

ONLY_FOR_ARCHS=	aarch64 amd64
ONLY_FOR_ARCHS_REASON=	the gopsutil library has no FreeBSD code for riscv64; only amd64 is tested

USES=		go:1.26,modules
USE_RC_SUBR=	spire_agent spire_oidc spire_server
GO_MODULE=	github.com/spiffe/spire
GO_TARGET=	./cmd/spire-agent ./cmd/spire-server \
		./support/oidc-discovery-provider
# As upstream's release builds: the version without the "v" prefix.
GO_LDFLAGS=	-w -X github.com/spiffe/spire/pkg/common/version.gittag=${DISTVERSION}

SUB_FILES=	pkg-message
SUB_LIST=	SPIRE_USER=spire SPIRE_GROUP=spire \
		SPIRE_AGENT_USER=spireagent SPIRE_AGENT_GROUP=spireagent \
		SPIRE_OIDC_USER=spireoidc SPIRE_OIDC_GROUP=spireoidc

# spire runs the server; spireagent runs the agent (never as spire, which
# owns the server's keys); spireoidc runs the OIDC discovery provider, which
# answers the network and needs the keys of neither.
USERS=		spire spireagent spireoidc
GROUPS=		spire spireagent spireoidc

PORTDOCS=	README.5BSD
PORTEXAMPLES=	oidc-publish.sh

OPTIONS_DEFINE=	DOCS EXAMPLES

# New FreeBSD source files of the port (LOCAL_PEERCRED peer credentials,
# the caller check, the unix attestor's process info and their tests), and
# in src/vendor the FreeBSD stubs that go-tdx-guest (#101) and go-sev-guest
# (#189) have merged: delete each when SPIRE's go.mod has a version with it.
post-patch:
	(cd ${FILESDIR}/src && ${COPYTREE_SHARE} . ${WRKSRC})

post-install:
	@${MKDIR} ${STAGEDIR}${ETCDIR}
	${INSTALL_DATA} ${FILESDIR}/server.conf.sample ${STAGEDIR}${ETCDIR}
	${INSTALL_DATA} ${FILESDIR}/agent.conf.sample ${STAGEDIR}${ETCDIR}
	${INSTALL_DATA} ${FILESDIR}/oidc-discovery-provider.conf.sample ${STAGEDIR}${ETCDIR}
	@${MKDIR} ${STAGEDIR}${ETCDIR}/oidc

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${.CURDIR}/README.5BSD ${STAGEDIR}${DOCSDIR}

post-install-EXAMPLES-on:
	@${MKDIR} ${STAGEDIR}${EXAMPLESDIR}
	${INSTALL_SCRIPT} ${FILESDIR}/oidc-publish.sh ${STAGEDIR}${EXAMPLESDIR}

.include <bsd.port.mk>
