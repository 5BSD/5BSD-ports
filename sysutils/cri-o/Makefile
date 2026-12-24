PORTNAME=	cri-o
DISTVERSION=	1.37.0.g20260806
PORTREVISION=	52
CATEGORIES=	sysutils

MAINTAINER=	ports@FreeBSD.org
COMMENT=	Experimental FreeBSD Kubernetes CRI runtime using ocijail
WWW=		https://github.com/dfr/cri-o

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

RUN_DEPENDS=	conmon>=2.2.1_11:sysutils/conmon \
		ocijail>=0.6.1.20261016_4:sysutils/ocijail \
		containernetworking-plugins>=0.6_21:net/containernetworking-plugins \
		container-libs-common>=0:sysutils/containers-common
USES=		go:1.26,modules
USE_GITHUB=	yes
USE_RC_SUBR=	crio
GH_ACCOUNT=	dfr
# Tracking branch: freebsd-wip-1.37.0
GH_TAGNAME=	ae934645818a4fbdc23769d60a9cd5de0fe79c84
GO_TARGET=	./cmd/crio
GO_ENV+=	GOTOOLCHAIN=local
GO_LDFLAGS=	-X github.com/cri-o/cri-o/internal/version.buildCommit=${GH_TAGNAME}
GO_BUILDFLAGS+=	-tags=containers_image_openpgp,containers_image_ostree_stub
PLIST_FILES=	bin/crio \
		libexec/crio/cni-fexec

# The helper is intentionally packaged but is not selected by normal startup.
post-build:
	${CC} ${CPPFLAGS} ${CFLAGS} -o ${WRKDIR}/crio-cni-fexec ${WRKSRC}/internal/cnifexec/launcher/launcher.c

post-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/libexec/crio
	${INSTALL_PROGRAM} ${WRKDIR}/crio-cni-fexec ${STAGEDIR}${PREFIX}/libexec/crio/cni-fexec
	${CHMOD} 0555 ${STAGEDIR}${PREFIX}/libexec/crio/cni-fexec

.include <bsd.port.mk>
