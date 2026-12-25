PORTNAME=	opa-envoy-plugin
DISTVERSIONPREFIX=	v
DISTVERSION=	1.23.3
DISTVERSIONSUFFIX=	-envoy
PORTREVISION=	1
CATEGORIES=	sysutils

MAINTAINER=	kory@5bsd.org
COMMENT=	Open Policy Agent server that decides requests for Envoy
WWW=		https://www.openpolicyagent.org/docs/envoy \
		https://github.com/open-policy-agent/opa-envoy-plugin

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.26+,modules
USE_RC_SUBR=	opa_envoy

GO_MODULE=	github.com/open-policy-agent/opa-envoy-plugin
GO_TARGET=	./cmd/opa-envoy-plugin

# The account of sysutils/opa: this is the same server with one more listener.
USERS=		opa
GROUPS=		opa

SUB_FILES=	pkg-message
SUB_LIST=	OPA_USER=${USERS}

PLIST_FILES=	bin/opa-envoy-plugin \
		"@sample(root,opa,0640) ${ETCDIR_REL}/config.yaml.sample"
PLIST_DIRS=	${ETCDIR_REL}/policies

post-install:
	@${MKDIR} ${STAGEDIR}${ETCDIR}/policies
	${INSTALL_DATA} ${FILESDIR}/config.yaml.sample ${STAGEDIR}${ETCDIR}

.include <bsd.port.mk>
