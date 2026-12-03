PORTNAME=	csi-driver-host-path
DISTVERSIONPREFIX=	v
DISTVERSION=	1.19.0
PORTREVISION=	20
CATEGORIES=	sysutils

MAINTAINER=	ports@5bsd.org
COMMENT=	Kubernetes CSI sample filesystem host-path driver
WWW=		https://github.com/kubernetes-csi/csi-driver-host-path
LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.26,modules
USE_GITHUB=	yes
GH_ACCOUNT=	kubernetes-csi
GH_PROJECT=	csi-driver-host-path
GO_BUILDFLAGS=	-mod=vendor -ldflags="-X main.version=v${DISTVERSION}"
GO_TARGET=	./cmd/hostpathplugin:csi-driver-host-path
GO_TESTTARGET=	./pkg/hostpath ./pkg/state k8s.io/kubernetes/pkg/volume/util/fs
GO_TESTFLAGS+=	-count=1 -timeout=10m
USE_RC_SUBR=	csi_driver_host_path
PLIST_FILES=	bin/csi-driver-host-path

.include <bsd.port.mk>
