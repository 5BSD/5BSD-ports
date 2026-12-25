PORTNAME=	spire
DISTVERSIONPREFIX=	v
DISTVERSION=	1.15.4
PORTREVISION=	2
CATEGORIES=	security

MAINTAINER=	kory@5bsd.org
COMMENT=	SPIFFE Runtime Environment identity server and agent
WWW=		https://spiffe.io/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

ONLY_FOR_ARCHS=	aarch64 amd64 riscv64
ONLY_FOR_ARCHS_REASON=	the 5BSD kinfo_proc mirror (pkg/common/bsdproc) is checked against the 64-bit layout at compile time; only amd64 is tested

USES=		go:1.26,modules
USE_RC_SUBR=	spire_agent spire_server
GO_MODULE=	github.com/spiffe/spire
GO_TARGET=	./cmd/spire-agent ./cmd/spire-server
# As upstream's release builds: the version without the "v" prefix.
GO_LDFLAGS=	-w -X github.com/spiffe/spire/pkg/common/version.gittag=${DISTVERSION}

SUB_FILES=	pkg-message
SUB_LIST=	SPIRE_USER=spire SPIRE_GROUP=spire \
		SPIRE_AGENT_USER=spireagent SPIRE_AGENT_GROUP=spireagent

# spire runs the server; spireagent runs the agent (never as spire, which
# owns the server's keys).
USERS=		spire spireagent
GROUPS=		spire spireagent

PORTDOCS=	README.5BSD

OPTIONS_DEFINE=	DOCS

# New FreeBSD source files of the port (LOCAL_PEERCRED peer credentials,
# the caller check, the unix attestor's process info and their tests).
post-patch:
	(cd ${FILESDIR}/src && ${COPYTREE_SHARE} . ${WRKSRC})

post-install:
	@${MKDIR} ${STAGEDIR}${ETCDIR}
	${INSTALL_DATA} ${FILESDIR}/server.conf.sample ${STAGEDIR}${ETCDIR}
	${INSTALL_DATA} ${FILESDIR}/agent.conf.sample ${STAGEDIR}${ETCDIR}

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${.CURDIR}/README.5BSD ${STAGEDIR}${DOCSDIR}

.include <bsd.port.mk>
