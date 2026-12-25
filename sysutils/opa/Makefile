PORTNAME=	opa
DISTVERSIONPREFIX=	v
DISTVERSION=	1.23.3
CATEGORIES=	sysutils

MAINTAINER=	yuri@FreeBSD.org
COMMENT=	Open Policy Agent for policy enforcement across the entire stack
WWW=		https://www.openpolicyagent.org/ \
		https://github.com/open-policy-agent/opa

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		cpe go:modules
CPE_VENDOR=	openpolicyagent
CPE_PRODUCT=	open_policy_agent
USE_RC_SUBR=	opa

GO_MODULE=	github.com/open-policy-agent/opa
# TestJSONSerialization compares the Prometheus Go collector's metrics with a
# fixed list; the set depends on the Go release (go.mod declares go 1.26.0,
# the port builds with GO_DEFAULT).  To be confirmed in a guest run.
GO_TESTFLAGS+=	-skip TestJSONSerialization

USERS=		opa
GROUPS=		opa

SUB_FILES=	pkg-message
SUB_LIST=	OPA_USER=${USERS}

PLIST_FILES=	bin/${PORTNAME}
PLIST_DIRS=	${ETCDIR_REL}/policies ${ETCDIR_REL}

post-install:
	@${MKDIR} ${STAGEDIR}${ETCDIR}/policies

.include <bsd.port.mk>
