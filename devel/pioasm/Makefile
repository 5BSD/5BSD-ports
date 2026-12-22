PORTNAME=	pioasm
DISTVERSION=	2.3.1
CATEGORIES=	devel

MAINTAINER=	kory@5bsd.org
COMMENT=	PIO assembler for Raspberry Pi Pico microcontrollers
WWW=		https://github.com/raspberrypi/pico-sdk

BROKEN=		unfinished 5BSD port: see devel/esp-idf/STATUS.5BSD

LICENSE=	BSD3CLAUSE
LICENSE_FILE=	${WRKSRC}/../../LICENSE.TXT

USES=		cmake
USE_GITHUB=	yes
GH_ACCOUNT=	raspberrypi
GH_PROJECT=	pico-sdk
WRKSRC_SUBDIR=	tools/pioasm
CMAKE_ARGS=	-DPIOASM_VERSION_STRING=${DISTVERSION}

post-install:
	@${FIND} -s ${STAGEDIR}${PREFIX}/bin/pioasm \
	    ${STAGEDIR}${PREFIX}/lib/cmake/pioasm \
	    \( -type f -o -type l \) | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,,' >> ${TMPPLIST}

do-test:
	${STAGEDIR}${PREFIX}/bin/pioasm -o c-sdk ${FILESDIR}/rp2350-smoke.pio ${WRKDIR}/rp2350-smoke.h
	${GREP} -q '#define test_rp2350_pio_version 1' ${WRKDIR}/rp2350-smoke.h
	${GREP} -q '0xe001' ${WRKDIR}/rp2350-smoke.h
	${GREP} -q '0xe000' ${WRKDIR}/rp2350-smoke.h

.include <bsd.port.mk>
