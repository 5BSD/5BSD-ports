PORTNAME=	spire
DISTVERSIONPREFIX=	v
DISTVERSION=	1.15.4
CATEGORIES=	security

MAINTAINER=	kory@5bsd.org
COMMENT=	SPIFFE Runtime Environment identity server and agent
WWW=		https://spiffe.io/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

# Remove only when the native Workload API identity boundary is qualified.
BROKEN=		5BSD workload peer identification is not implemented

USES=		go:1.26,modules
GO_MODULE=	github.com/spiffe/spire
GO_TARGET=	./cmd/spire-agent ./cmd/spire-server
PATCH_STRIP=	-p1
PLIST_FILES=	bin/spire-agent bin/spire-server

post-patch:
	${CP} ${FILESDIR}/nodeattestor_freebsd.go ${WRKSRC}/pkg/agent/catalog/
	${CP} ${FILESDIR}/nodeattestor_platform.go ${WRKSRC}/pkg/agent/catalog/
	${CP} ${FILESDIR}/uds_freebsd.go ${WRKSRC}/pkg/common/peertracker/
	${CP} ${FILESDIR}/listener_default_freebsd.go ${WRKSRC}/pkg/common/peertracker/
	${CP} ${FILESDIR}/listener_default_posix.go ${WRKSRC}/pkg/common/peertracker/
	${CP} ${FILESDIR}/tracker_freebsd.go ${WRKSRC}/pkg/common/peertracker/

.include <bsd.port.mk>
