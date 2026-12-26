PORTNAME=	agentgateway
DISTVERSIONPREFIX=	v
DISTVERSION=	1.8.1
CATEGORIES=	net www

MAINTAINER=	kory@5bsd.org
COMMENT=	Gateway for MCP, agent-to-agent and language model traffic
WWW=		https://agentgateway.dev/ \
		https://github.com/agentgateway/agentgateway

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

ONLY_FOR_ARCHS=	aarch64 amd64
ONLY_FOR_ARCHS_REASON=	only 64-bit is supported; only amd64 is tested

BUILD_DEPENDS=	bash:shells/bash
LIB_DEPENDS=	libzstd.so:archivers/zstd

USES=		cargo sqlite
USE_GITHUB=	yes
USE_RC_SUBR=	agentgateway

# Only the gateway: not the Kubernetes controller and its agctl command.
CARGO_BUILD_ARGS=	--package agentgateway-app
CARGO_TEST_ARGS=	--package agentgateway-app
CARGO_INSTALL_PATH=	crates/agentgateway-app
# Upstream's default features minus the bundled jemalloc and mimalloc: the
# allocator is libc's.
CARGO_FEATURES=	--no-default-features crypto-aws-lc
CARGO_ENV=	LIBSQLITE3_SYS_USE_PKG_CONFIG=1
# Read by tools/report_build_info.sh, which would otherwise ask git.
MAKE_ENV=	GIT_REVISION=${DISTVERSIONFULL} \
		IGNORE_DIRTY_TREE=1 \
		VERSION=${DISTVERSIONFULL}

# Upstream's release profile has LTO already.  The framework's also makes a
# panic end the process, where upstream's ends only the connection it hit.
WITHOUT_LTO=	yes

USERS=		agentgateway
GROUPS=		agentgateway

SUB_FILES=	agentgateway-service pkg-message
SUB_LIST=	AGENTGATEWAY_GROUP=${GROUPS} \
		AGENTGATEWAY_USER=${USERS}

PORTDOCS=	README.5BSD
PORTEXAMPLES=	*

PLIST_FILES=	"@sample(root,${GROUPS},0640) ${ETCDIR_REL}/config.yaml.sample" \
		"@sample(root,${GROUPS},0640) ${ETCDIR_REL}/environment.sample" \
		bin/agentgateway \
		libexec/agentgateway-service

OPTIONS_DEFINE=	DOCS EXAMPLES

post-install:
	${STRIP_CMD} ${STAGEDIR}${PREFIX}/bin/agentgateway
	@${MKDIR} ${STAGEDIR}${ETCDIR} ${STAGEDIR}${PREFIX}/libexec
	${INSTALL_SCRIPT} ${WRKDIR}/agentgateway-service \
		${STAGEDIR}${PREFIX}/libexec
	${INSTALL_DATA} ${FILESDIR}/config.yaml.sample \
		${FILESDIR}/environment.sample ${STAGEDIR}${ETCDIR}

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${.CURDIR}/README.5BSD ${STAGEDIR}${DOCSDIR}

post-install-EXAMPLES-on:
	@${MKDIR} ${STAGEDIR}${EXAMPLESDIR}
	${INSTALL_DATA} ${FILESDIR}/examples/*.yaml ${STAGEDIR}${EXAMPLESDIR}

.include <bsd.port.mk>
