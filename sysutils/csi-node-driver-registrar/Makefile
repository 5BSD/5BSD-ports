PORTNAME=	csi-node-driver-registrar
DISTVERSIONPREFIX=	v
DISTVERSION=	2.18.0
PORTREVISION=	2
CATEGORIES=	sysutils

MAINTAINER=	ports@5bsd.org
COMMENT=	Kubernetes CSI node registration service
WWW=		https://github.com/kubernetes-csi/node-driver-registrar
LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.26,modules
USE_GITHUB=	yes
GH_ACCOUNT=	kubernetes-csi
GH_PROJECT=	node-driver-registrar
GO_BUILDFLAGS=	-mod=vendor -ldflags="-X main.version=v${DISTVERSION}"
GO_TARGET=	./cmd/csi-node-driver-registrar:csi-node-driver-registrar
GO_TESTTARGET=	./cmd/csi-node-driver-registrar ./pkg/util
GO_TESTFLAGS+=	-count=1 -timeout=10m
USE_RC_SUBR=	csi_node_driver_registrar
PLIST_FILES=	bin/csi-node-driver-registrar

.include <bsd.port.mk>
