PORTNAME=	cri-tools
DISTVERSION=	1.36.0
PORTREVISION=	5
CATEGORIES=	sysutils

MAINTAINER=	ports@FreeBSD.org
COMMENT=	CLI and validation tools for the Kubernetes container runtime interface
WWW=		https://github.com/kubernetes-sigs/cri-tools

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.26,modules
USE_GITHUB=	yes
GH_ACCOUNT=	kubernetes-sigs
GH_TAGNAME=	88d8ad9d40f82726fda53c2d271e6172b4c619c9
GO_ENV+=	GOTOOLCHAIN=local
GO_TARGET=	./cmd/crictl
GO_TESTTARGET=	./pkg/validate
GO_TESTFLAGS+=	-count=1 -p ${MAKE_JOBS_NUMBER}
GO_LDFLAGS=	-X sigs.k8s.io/cri-tools/pkg/version.Version=v${DISTVERSION}
PLIST_FILES=	bin/crictl bin/critest

post-build:
	cd ${WRKSRC} && ${SETENV} ${MAKE_ENV} ${GO_ENV} ${GO_CMD} test -c \
		-p ${MAKE_JOBS_NUMBER} -mod=vendor -ldflags="${GO_LDFLAGS}" \
		-o ${GO_WRKDIR_BIN}/critest ./cmd/critest

post-install:
	${INSTALL_PROGRAM} ${GO_WRKDIR_BIN}/critest ${STAGEDIR}${PREFIX}/bin/critest

.include <bsd.port.mk>
