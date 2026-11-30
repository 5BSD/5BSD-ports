PORTNAME=	kubernetes-control-plane
DISTVERSION=	1.36.1.g20260724
PORTREVISION=	3
CATEGORIES=	sysutils

MAINTAINER=	ports@FreeBSD.org
COMMENT=	Experimental native Kubernetes control-plane components for 5BSD
WWW=		https://github.com/dfr/kubernetes

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.26,modules
USE_GITHUB=	yes
GH_ACCOUNT=	dfr
GH_PROJECT=	kubernetes
# Tracking branch: freebsd-kubelet-v1.36.1; updates must be qualified together.
GH_TAGNAME=	edf7be819240b65fd16808e216d17f89a3b849eb
USE_RC_SUBR=	kube_apiserver kube_controller_manager kube_scheduler
GO_TARGET=	./cmd/kube-apiserver ./cmd/kube-controller-manager ./cmd/kube-scheduler
GO_ENV+=	GOTOOLCHAIN=local CGO_ENABLED=1
GO_LDFLAGS=	-X k8s.io/component-base/version.gitVersion=v1.36.1-5bsd.1 \
		-X k8s.io/component-base/version.gitCommit=${GH_TAGNAME} \
		-X k8s.io/component-base/version.gitMajor=1 \
		-X k8s.io/component-base/version.gitMinor=36
PLIST_FILES=	bin/kube-apiserver bin/kube-controller-manager bin/kube-scheduler
PLIST_FILES+=	"@sample etc/newsyslog.conf.d/kubernetes-control-plane.conf.sample"

# Ownership traversal uses portable os/syscall APIs. Keep the implementation
# and its regression tests in sync with the pinned upstream Linux version.
post-patch:
	${CP} ${WRKSRC}/pkg/volume/volume_linux.go ${WRKSRC}/pkg/volume/volume_freebsd.go
	${CP} ${WRKSRC}/pkg/volume/volume_linux_test.go ${WRKSRC}/pkg/volume/volume_freebsd_test.go
	${REINPLACE_CMD} -e 's|//go:build linux|//go:build freebsd|' \
		${WRKSRC}/pkg/volume/volume_freebsd.go \
		${WRKSRC}/pkg/volume/volume_freebsd_test.go

post-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d
	${INSTALL_DATA} ${FILESDIR}/kubernetes-control-plane.newsyslog.conf ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d/kubernetes-control-plane.conf.sample

.include <bsd.port.mk>
