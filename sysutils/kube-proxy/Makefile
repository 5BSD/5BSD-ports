PORTNAME=	kube-proxy
DISTVERSION=	1.36.1.g20260620
PORTREVISION=	14
CATEGORIES=	sysutils

MAINTAINER=	ports@FreeBSD.org
COMMENT=	Experimental FreeBSD Kubernetes kube-proxy for 5BSD qualification
WWW=		https://github.com/dfr/kubernetes

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.26,modules
USE_GITHUB=	yes
USE_RC_SUBR=	kube_proxy
GH_ACCOUNT=	dfr
GH_PROJECT=	kubernetes
# Tracking branch: freebsd-proxy-v1.36.1; updates must be qualified together.
GH_TAGNAME=	852d2e3b7a01325a123199ac93e328079e00c920
GO_TARGET=	./cmd/kube-proxy
GO_ENV+=	GOTOOLCHAIN=local CGO_ENABLED=1
GO_LDFLAGS=	-X k8s.io/component-base/version.gitVersion=v1.36.1-5bsd.1 \
		-X k8s.io/component-base/version.gitCommit=${GH_TAGNAME} \
		-X k8s.io/component-base/version.gitMajor=1 \
		-X k8s.io/component-base/version.gitMinor=36
PLIST_FILES=	bin/kube-proxy

.include <bsd.port.mk>
