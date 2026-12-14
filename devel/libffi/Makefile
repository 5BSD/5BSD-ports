PORTNAME=	libffi
DISTVERSION=	3.8.3
PORTREVISION=	1
CATEGORIES=	devel
MASTER_SITES=	https://github.com/${PORTNAME}/${PORTNAME}/releases/download/v${DISTVERSION}/

MAINTAINER=	kbowling@FreeBSD.org
COMMENT=	Foreign Function Interface
WWW=		https://sourceware.org/libffi/

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

TEST_DEPENDS=	runtest:misc/dejagnu

USES=		compiler:c11 cpe gmake libtool pathfix
CPE_VENDOR=	libffi_project
USE_LDCONFIG=	yes
GNU_CONFIGURE=	yes

CONFIGURE_ARGS=	--disable-multi-os-directory
INSTALL_TARGET=	install-strip
TEST_TARGET=	check

LDFLAGS+=	-Wl,--undefined-version

INFO=		libffi

# Automake can report success when the DejaGnu driver cannot start.
pre-test:
	${RM} ${WRKSRC}/${CONFIGURE_TARGET}/testsuite/libffi.sum
	@${SETENV} ${TEST_ENV} runtest --version > /dev/null

post-test:
	@${GREP} -Eq '^# of expected passes[[:space:]]+[1-9][0-9]*' \
		${WRKSRC}/${CONFIGURE_TARGET}/testsuite/libffi.sum || \
		(${ECHO_MSG} "libffi DejaGnu suite did not report passing tests"; exit 1)

post-patch:
	@${REINPLACE_CMD} -e 's| -Wno-psabi||g' \
		${WRKSRC}/testsuite/lib/libffi.exp

.include <bsd.port.mk>
