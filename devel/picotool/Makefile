PORTNAME=	picotool
DISTVERSION=	2.3.1
PORTREVISION=	2
CATEGORIES=	devel

MAINTAINER=	kory@5bsd.org
COMMENT=	Pico firmware and device management tool
WWW=		https://github.com/raspberrypi/picotool

# Root license only; bundled code and firmware licenses need full review.
BROKEN=		unfinished 5BSD port: see devel/esp-idf/STATUS.5BSD

LICENSE=	BSD3CLAUSE
LICENSE_FILE=	${WRKSRC}/LICENSE.TXT

USES=		cmake pkgconfig
USE_GITHUB=	yes
GH_ACCOUNT=	raspberrypi
# Build from pinned SDK sources so the SDK can depend on picotool.
GH_TUPLE=	raspberrypi:pico-sdk:${DISTVERSION}:sdk \
		Mbed-TLS:mbedtls:0bebf8b8c7f07abe3571ded48a11aa907a1ffb20:mbedtls
PICO_SDK_PATH?=	${WRKSRC_sdk}
CMAKE_ARGS=	-DPICO_SDK_PATH=${PICO_SDK_PATH} \
		-DPICO_MBEDTLS_PATH=${WRKSRC_mbedtls}

post-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/share/picotool/licenses
	${INSTALL_DATA} ${WRKSRC}/clipp/LICENSE ${STAGEDIR}${PREFIX}/share/picotool/licenses/clipp.txt
	${INSTALL_DATA} ${WRKSRC}/lib/oofatfs/LICENSE ${STAGEDIR}${PREFIX}/share/picotool/licenses/oofatfs.txt
	${INSTALL_DATA} ${WRKSRC}/lib/littlefs/LICENSE.md ${STAGEDIR}${PREFIX}/share/picotool/licenses/littlefs.txt
	${INSTALL_DATA} ${WRKSRC}/lib/nlohmann_json/LICENSE.MIT ${STAGEDIR}${PREFIX}/share/picotool/licenses/nlohmann-json.txt
	${INSTALL_DATA} ${WRKSRC_mbedtls}/LICENSE ${STAGEDIR}${PREFIX}/share/picotool/licenses/mbedtls.txt
	${INSTALL_DATA} ${FILESDIR}/whereami-LICENSE.MIT ${STAGEDIR}${PREFIX}/share/picotool/licenses/whereami.txt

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
	${STAGEDIR}${PREFIX}/bin/picotool uf2 convert ${WRKDIR}/smoke.bin ${WRKDIR}/smoke-arm-s.uf2 --family 0xe48bff59 --platform rp2350
	/usr/bin/od -An -tx1 -N32 ${WRKDIR}/smoke-arm-s.uf2 > ${WRKDIR}/smoke-arm-s-header.txt
	${GREP} -Eq '55 +46 +32 +0a +57 +51 +5d +9e +00 +20 +00 +00 +00 +00 +00 +10' ${WRKDIR}/smoke-arm-s-header.txt
	${GREP} -Eq '59 +ff +8b +e4' ${WRKDIR}/smoke-arm-s-header.txt
	${STAGEDIR}${PREFIX}/bin/picotool info ${WRKDIR}/smoke-arm-s.uf2 > ${WRKDIR}/smoke-arm-s-info.txt
	${GREP} -q 'rp2350-arm-s' ${WRKDIR}/smoke-arm-s-info.txt
	${STAGEDIR}${PREFIX}/bin/picotool uf2 convert ${WRKDIR}/smoke.bin ${WRKDIR}/smoke-arm-ns.uf2 --family 0xe48bff5b --platform rp2350
	/usr/bin/od -An -tx1 -N32 ${WRKDIR}/smoke-arm-ns.uf2 > ${WRKDIR}/smoke-arm-ns-header.txt
	${GREP} -Eq '55 +46 +32 +0a +57 +51 +5d +9e +00 +20 +00 +00 +00 +00 +00 +10' ${WRKDIR}/smoke-arm-ns-header.txt
	${GREP} -Eq '5b +ff +8b +e4' ${WRKDIR}/smoke-arm-ns-header.txt
	${STAGEDIR}${PREFIX}/bin/picotool info ${WRKDIR}/smoke-arm-ns.uf2 > ${WRKDIR}/smoke-arm-ns-info.txt
	${GREP} -q 'rp2350-arm-ns' ${WRKDIR}/smoke-arm-ns-info.txt
	${CC} ${CFLAGS} -fPIC -shared ${FILESDIR}/test-usb-denied.c -o ${WRKDIR}/test-usb-denied.so
	@if ${SETENV} LD_PRELOAD=${WRKDIR}/test-usb-denied.so ${STAGEDIR}${PREFIX}/bin/picotool info > ${WRKDIR}/usb-denied.txt 2>&1; then \
	    ${ECHO_MSG} "Mock USB access denial unexpectedly succeeded"; exit 1; \
	fi
	${GREP} -q 'RP2350 device at bus 4, address 7' ${WRKDIR}/usb-denied.txt
	${GREP} -q 'check your permissions' ${WRKDIR}/usb-denied.txt
	@! ${GREP} -q 'Zadig' ${WRKDIR}/usb-denied.txt
	@set -e; for image in smoke.uf2 smoke-arm-s.uf2 smoke-arm-ns.uf2; do \
	    if ${SETENV} LD_PRELOAD=${WRKDIR}/test-usb-denied.so ${STAGEDIR}${PREFIX}/bin/picotool load --verify ${WRKDIR}/$${image} > ${WRKDIR}/usb-load-denied.txt 2>&1; then \
	        ${ECHO_MSG} "Mock USB load unexpectedly succeeded for $${image}"; exit 1; \
	    fi; \
	    ${GREP} -q 'RP2350 device at bus 4, address 7' ${WRKDIR}/usb-load-denied.txt; \
	    ${GREP} -q 'check your permissions' ${WRKDIR}/usb-load-denied.txt; \
	    if ${GREP} -q 'Zadig' ${WRKDIR}/usb-load-denied.txt; then exit 1; fi; \
	    ${ECHO_MSG} "Mock USB load denied as expected for $${image}"; \
	done
	@if ${SETENV} PICOTOOL_TEST_STDIO=1 LD_PRELOAD=${WRKDIR}/test-usb-denied.so ${STAGEDIR}${PREFIX}/bin/picotool info > ${WRKDIR}/usb-stdio-denied.txt 2>&1; then \
	    ${ECHO_MSG} "Mock USB serial access denial unexpectedly succeeded"; exit 1; \
	fi
	${GREP} -q 'RP2350 device at bus 4, address 7' ${WRKDIR}/usb-stdio-denied.txt
	${GREP} -q 'USB serial connection' ${WRKDIR}/usb-stdio-denied.txt
	@! ${GREP} -q 'Zadig' ${WRKDIR}/usb-stdio-denied.txt
	@if ${SETENV} PICOTOOL_TEST_FOREIGN=1 LD_PRELOAD=${WRKDIR}/test-usb-denied.so ${STAGEDIR}${PREFIX}/bin/picotool info > ${WRKDIR}/usb-foreign.txt 2>&1; then \
	    ${ECHO_MSG} "Mock non-Pico device unexpectedly matched"; exit 1; \
	fi
	${GREP} -q 'No accessible RP-series devices' ${WRKDIR}/usb-foreign.txt
	@! ${GREP} -q 'RP2350 device at bus 4, address 7' ${WRKDIR}/usb-foreign.txt
.if defined(PICOTOOL_HARDWARE_TEST)
	${STAGEDIR}${PREFIX}/bin/picotool info
	${STAGEDIR}${PREFIX}/bin/picotool load --verify "${PICOTOOL_TEST_UF2}"
.endif

.include <bsd.port.mk>
