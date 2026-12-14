PORTNAME=	picotool
DISTVERSION=	2.3.1
CATEGORIES=	devel

MAINTAINER=	kory@5bsd.org
COMMENT=	Pico firmware and device management tool
WWW=		https://github.com/raspberrypi/picotool

LICENSE=	BSD3CLAUSE
LICENSE_FILE=	${WRKSRC}/LICENSE.TXT

BUILD_DEPENDS=	${LOCALBASE}/share/pico-sdk/pico_sdk_init.cmake:devel/pico-sdk
USES=		cmake pkgconfig
USE_GITHUB=	yes
GH_ACCOUNT=	raspberrypi
PICO_SDK_PATH?=	${LOCALBASE}/share/pico-sdk
CMAKE_ARGS=	-DPICO_SDK_PATH=${PICO_SDK_PATH}

post-build:
	${BUILD_WRKSRC}/picotool help > ${WRKDIR}/picotool-help.txt
	${GREP} -q 'picotool load ' ${WRKDIR}/picotool-help.txt
	${GREP} -q 'picotool info ' ${WRKDIR}/picotool-help.txt

.if defined(PICOTOOL_HARDWARE_TEST)
pre-test:
	@test -n "${PICOTOOL_TEST_UF2}" && test -f "${PICOTOOL_TEST_UF2}" || { \
	    ${ECHO_MSG} "PICOTOOL_HARDWARE_TEST requires PICOTOOL_TEST_UF2 to name a firmware file"; \
	    exit 1; \
	}
.endif

do-test:
	${STAGEDIR}${PREFIX}/bin/picotool version
	${STAGEDIR}${PREFIX}/bin/picotool help > ${WRKDIR}/picotool-help.txt
	${GREP} -q 'picotool load ' ${WRKDIR}/picotool-help.txt
	${GREP} -q 'picotool info ' ${WRKDIR}/picotool-help.txt
	${PRINTF} '\001\002\003\004' > ${WRKDIR}/smoke.bin
	${STAGEDIR}${PREFIX}/bin/picotool uf2 convert ${WRKDIR}/smoke.bin ${WRKDIR}/smoke.uf2 --family 0xe48bff5a --platform rp2350
	/usr/bin/od -An -tx1 -N32 ${WRKDIR}/smoke.uf2 > ${WRKDIR}/smoke-header.txt
	${GREP} -Eq '55 +46 +32 +0a +57 +51 +5d +9e +00 +20 +00 +00 +00 +00 +00 +10' ${WRKDIR}/smoke-header.txt
	${GREP} -Eq '5a +ff +8b +e4' ${WRKDIR}/smoke-header.txt
	${STAGEDIR}${PREFIX}/bin/picotool info ${WRKDIR}/smoke.uf2 > ${WRKDIR}/smoke-info.txt
	${GREP} -q 'rp2350-riscv' ${WRKDIR}/smoke-info.txt
.if defined(PICOTOOL_HARDWARE_TEST)
	${STAGEDIR}${PREFIX}/bin/picotool info
	${STAGEDIR}${PREFIX}/bin/picotool load --verify "${PICOTOOL_TEST_UF2}"
.endif

.include <bsd.port.mk>
