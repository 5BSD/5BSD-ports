PORTNAME=	csi-external-provisioner
DISTVERSIONPREFIX=	v
DISTVERSION=	6.4.0
PORTREVISION=	1
CATEGORIES=	sysutils
MAINTAINER=	ports@5bsd.org
COMMENT=	Upstream Kubernetes CSI dynamic volume provisioner
WWW=		https://github.com/kubernetes-csi/external-provisioner
LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE
USES=		go:1.26,modules
USE_GITHUB=	yes
GH_ACCOUNT=	kubernetes-csi
GH_PROJECT=	external-provisioner
GO_TARGET=	./cmd/csi-provisioner:csi-external-provisioner
GO_BUILDFLAGS=	-ldflags="-X main.version=v${DISTVERSION}"
GO_TESTTARGET=	./pkg/controller
GO_TESTFLAGS+=	-count=1 -timeout=15m
USE_RC_SUBR=	csi_external_provisioner
PLIST_FILES=	bin/csi-external-provisioner
PORTEXAMPLES=	*
OPTIONS_DEFINE=	EXAMPLES
OPTIONS_DEFAULT=	EXAMPLES
post-install-EXAMPLES-on:
	${MKDIR} ${STAGEDIR}${EXAMPLESDIR}
	${INSTALL_DATA} ${FILESDIR}/../examples/* ${STAGEDIR}${EXAMPLESDIR}
.include <bsd.port.mk>
