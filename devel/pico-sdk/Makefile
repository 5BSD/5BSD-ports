PORTNAME=	pico-sdk
DISTVERSION=	2.3.1
PORTREVISION=	7
CATEGORIES=	devel

MAINTAINER=	kory@5bsd.org
COMMENT=	Raspberry Pi Pico C/C++ SDK
WWW=		https://github.com/raspberrypi/pico-sdk

# Root license only; bundled component terms still need a full review.
BROKEN=		unfinished 5BSD port: see devel/esp-idf/STATUS.5BSD

LICENSE=	BSD3CLAUSE
LICENSE_FILE=	${WRKSRC}/LICENSE.TXT

RUN_DEPENDS=	bash:shells/bash \
		cmake:devel/cmake-core \
		ninja:devel/ninja \
		pioasm>=2.3.1:devel/pioasm \
		picotool>=2.3.1_1:devel/picotool
USES=		python:3.10+ shebangfix
SHEBANG_GLOB=	*.py *.sh
SHEBANG_FILES=	src/rp2350/boot_stage2/pad \
		src/rp2040/boot_stage2/pad_checksum \
		lib/lwip/contrib/ports/unix/setup-tapif

USE_GITHUB=	yes
GH_ACCOUNT=	raspberrypi
GH_TUPLE=	hathach:tinyusb:86ad6e56c1700e85f1c5678607a762cfe3aa2f47:tinyusb/lib/tinyusb \
		georgerobotics:cyw43-driver:055d64274b014dd7b1c2fc94d26e8a18face7124:cyw43/lib/cyw43-driver \
		lwip-tcpip:lwip:77dcd25a72509eb83f72b033d219b1d40cd8eb95:lwip/lib/lwip \
		Mbed-TLS:mbedtls:0bebf8b8c7f07abe3571ded48a11aa907a1ffb20:mbedtls/lib/mbedtls \
		bluekitchen:btstack:eb0bb8b5ea6d234ccb940313b47f7a5c3b4e20ec:btstack/lib/btstack \
		Mbed-TLS:mbedtls-framework:dff9da04438d712f7647fd995bc90fadd0c0e2ce:framework/lib/mbedtls/framework

NO_BUILD=	yes
NO_ARCH=	yes

post-patch:
	${CHMOD} -x ${WRKSRC}/lib/btstack/port/zephyr/env-ncs.sh \
	    ${WRKSRC}/lib/btstack/port/zephyr/env-zephyr.sh

do-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/share/pico-sdk
	${CP} -Rp ${WRKSRC}/. ${STAGEDIR}${PREFIX}/share/pico-sdk
	${INSTALL_DATA} ${FILESDIR}/android-support-r19-NOTICE.txt \
	    ${STAGEDIR}${PREFIX}/share/pico-sdk/lib/btstack/port/mtk/LEScan/libs/NOTICE.android-support-v4.txt
	${INSTALL_DATA} ${FILESDIR}/android-support-r19-NOTICE.txt \
	    ${STAGEDIR}${PREFIX}/share/pico-sdk/lib/btstack/port/mtk/SPPClient/libs/NOTICE.android-support-v4.txt
	${MKDIR} ${STAGEDIR}${PREFIX}/share/pico-sdk-bazel
	${INSTALL_DATA} ${FILESDIR}/bazel/* ${STAGEDIR}${PREFIX}/share/pico-sdk-bazel

pre-package:
	${PYTHON_CMD} ${FILESDIR}/check-package-deps.py ${PKG_BIN} ${RUN_DEPENDS:C/.*/"&"/}

do-test:
	${PYTHON_CMD} ${FILESDIR}/check-notice-inventory.py ${STAGEDIR}${PREFIX}/share/pico-sdk ${.CURDIR}/license-notice-inventory.txt
	${PYTHON_CMD} ${FILESDIR}/check-notice-inventory.py ${STAGEDIR}${PREFIX}/share/pico-sdk ${.CURDIR}/bundled-binary-inventory.txt --reject-unlisted-binaries
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/check-notice-inventory-test.py ${FILESDIR}/check-notice-inventory.py
	${PYTHON_CMD} ${FILESDIR}/check-spdx-inventory.py ${STAGEDIR}${PREFIX}/share/pico-sdk ${.CURDIR}/spdx-marker-inventory.txt
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/check-spdx-inventory-test.py ${FILESDIR}/check-spdx-inventory.py
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/check-package-deps-test.py ${FILESDIR}/check-package-deps.py
	${PYTHON_CMD} ${FILESDIR}/bazel-runner-test.py ${STAGEDIR}${PREFIX}/share/pico-sdk-bazel/pico_sdk_runner.py
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/bazel-host-state-test.py ${STAGEDIR}${PREFIX}/share/pico-sdk-bazel/host_state.py

post-install:
	@${FIND} -s ${STAGEDIR}${PREFIX}/share/pico-sdk ${STAGEDIR}${PREFIX}/share/pico-sdk-bazel \
	    \( -type f -o -type l \) | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,,' >> ${TMPPLIST}
	@${FIND} -s ${STAGEDIR}${PREFIX}/share/pico-sdk -type d -empty | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,@dir ,' >> ${TMPPLIST}

.include <bsd.port.mk>
