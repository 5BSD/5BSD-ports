PORTNAME=	kubernetes-pause
DISTVERSION=	1.36.1.g20260724
CATEGORIES=	sysutils

MAINTAINER=	ports@FreeBSD.org
COMMENT=	Static native Kubernetes pod sandbox process for 5BSD
WWW=		https://github.com/dfr/kubernetes

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USE_GITHUB=	yes
GH_ACCOUNT=	dfr
GH_PROJECT=	kubernetes
GH_TAGNAME=	edf7be819240b65fd16808e216d17f89a3b849eb
NO_CONFIGURE=	yes
PLIST_FILES=	libexec/kubernetes/pause

do-build:
	${CC} ${CFLAGS} -static -DVERSION=v1.36.1-5bsd.1 \
		-o ${WRKDIR}/pause ${WRKSRC}/build/pause/linux/pause.c

do-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/libexec/kubernetes
	${INSTALL_PROGRAM} ${WRKDIR}/pause ${STAGEDIR}${PREFIX}/libexec/kubernetes/pause

.include <bsd.port.mk>
