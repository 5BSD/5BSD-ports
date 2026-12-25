PORTNAME=	openfga
DISTVERSIONPREFIX=	v
DISTVERSION=	1.23.1
PORTREVISION=	1
CATEGORIES=	security

MAINTAINER=	kory@5bsd.org
COMMENT=	Relationship-based authorization server (Google Zanzibar style)
WWW=		https://openfga.dev/ \
		https://github.com/openfga/openfga

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

ONLY_FOR_ARCHS=	aarch64 amd64
ONLY_FOR_ARCHS_REASON=	only 64-bit is supported; only amd64 is tested

USES=		go:1.26+,modules
USE_RC_SUBR=	openfga

GO_MODULE=	github.com/openfga/openfga
GO_TARGET=	./cmd/openfga
# As upstream's release: a static binary, the SQLite store included (it is a
# Go translation, not the C library).
CGO_ENABLED=	0
GO_LDFLAGS=	-s -w \
		-X ${GO_MODULE}/internal/build.Version=${DISTVERSIONFULL} \
		-X ${GO_MODULE}/internal/build.Commit=${DISTVERSIONFULL}

USERS=		openfga
GROUPS=		openfga

SUB_FILES=	pkg-message
SUB_LIST=	OPENFGA_USER=${USERS} OPENFGA_GROUP=${GROUPS}

PLIST_FILES=	bin/openfga \
		"@sample(root,openfga,0640) ${ETCDIR_REL}/config.yaml.sample"

# The server reads config.yaml from fixed directories, not from an option.
post-patch:
	${REINPLACE_CMD} -e 's|"/etc/openfga"|"${ETCDIR}"|' \
		${WRKSRC}/cmd/root.go

post-install:
	@${MKDIR} ${STAGEDIR}${ETCDIR}
	${INSTALL_DATA} ${FILESDIR}/config.yaml.sample ${STAGEDIR}${ETCDIR}

.include <bsd.port.mk>
