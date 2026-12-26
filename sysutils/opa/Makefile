PORTNAME=	opa
DISTVERSIONPREFIX=	v
DISTVERSION=	1.23.3
PORTREVISION=	2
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

USERS=		opa
GROUPS=		opa

SUB_FILES=	pkg-message
SUB_LIST=	OPA_USER=${USERS}

PLIST_FILES=	bin/${PORTNAME}
PLIST_DIRS=	${ETCDIR_REL}/policies ${ETCDIR_REL}

post-install:
	@${MKDIR} ${STAGEDIR}${ETCDIR}/policies

.include <bsd.port.mk>
