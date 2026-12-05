PORTNAME=	kubeadm
DISTVERSION=	1.36.1.g20260719
PORTREVISION=	10
CATEGORIES=	sysutils

MAINTAINER=	ports@FreeBSD.org
COMMENT=	Experimental FreeBSD Kubernetes kubeadm for 5BSD qualification
WWW=		https://github.com/dfr/kubernetes

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.26,modules
USE_GITHUB=	yes
GH_ACCOUNT=	dfr
GH_PROJECT=	kubernetes
# Tracking branch: freebsd-kubeadm-v1.36.1; updates must be qualified together.
GH_TAGNAME=	0a9557e60f80d27f36b55c0e3e9c6702f5c773a5
GO_TARGET=	./cmd/kubeadm
GO_ENV+=	GOTOOLCHAIN=local CGO_ENABLED=1
GO_LDFLAGS=	-X k8s.io/component-base/version.gitVersion=v1.36.1-5bsd.1 \
		-X k8s.io/component-base/version.gitCommit=${GH_TAGNAME} \
		-X k8s.io/component-base/version.gitMajor=1 \
		-X k8s.io/component-base/version.gitMinor=36 \
		-X k8s.io/component-base/version.gitTreeState=clean
PLIST_FILES=	bin/kubeadm

.include <bsd.port.mk>
