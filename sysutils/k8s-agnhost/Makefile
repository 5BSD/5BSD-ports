PORTNAME=	k8s-agnhost
DISTVERSION=	1.36.1.g20260724
PORTREVISION=	1
CATEGORIES=	sysutils

MAINTAINER=	ports@FreeBSD.org
COMMENT=	Native Kubernetes test fixture binaries
WWW=		https://github.com/dfr/kubernetes

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.26,modules
USE_GITHUB=	yes
GH_ACCOUNT=	dfr
GH_PROJECT=	kubernetes
# Keep aligned with kubelet and Tools/5bsd-cloud/upstreams.json.
GH_TAGNAME=	edf7be819240b65fd16808e216d17f89a3b849eb
AGNHOST_VERSION=2.63.0
NNP_VERSION=	1.4
GO_TARGET=	./test/images/agnhost ./test/images/nonewprivs:k8s-nnp
CGO_ENABLED=	0
GO_ENV+=	GOTOOLCHAIN=local
GO_LDFLAGS=	-X main.Version=${AGNHOST_VERSION}
PLIST_FILES=	bin/agnhost bin/k8s-nnp

pre-build:
	@test "$$(cat ${WRKSRC}/test/images/agnhost/VERSION)" = "${AGNHOST_VERSION}"
	@test "$$(cat ${WRKSRC}/test/images/nonewprivs/VERSION)" = "${NNP_VERSION}"

.include <bsd.port.mk>
