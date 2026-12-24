PORTNAME=	esp-idf
DISTVERSIONPREFIX=	v
DISTVERSION=	6.1.1
PORTREVISION=	3
CATEGORIES=	devel

MAINTAINER=	ports@5bsd.org
COMMENT=	Espressif IoT Development Framework
WWW=		https://github.com/espressif/esp-idf

# Root license; bundled component metadata still needs a full review.
BROKEN=		unfinished 5BSD port: see devel/esp-idf/STATUS.5BSD

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

# SDK packaging is incomplete; do not ship a package missing required tools.
# esptool carries PORTEPOCH=1; its bounds include that epoch.
RUN_DEPENDS=	bash:shells/bash \
		expect:lang/expect \
		cmake:devel/cmake-core \
		ninja:devel/ninja \
		${LOCALBASE}/riscv32-esp-elf-idf61/bin/riscv32-esp-elf-gcc:devel/riscv32-esp-elf@idf61 \
		riscv32-esp-elf-gdb>=17.1.20260402_1:devel/riscv32-esp-elf-gdb \
		openocd-esp32>=0.12.0.20260831:devel/openocd-esp32 \
		esp-rom-elfs>=20260528:devel/esp-rom-elfs \
		${PYTHON_PKGNAMEPREFIX}setuptools-esp-idf>=64:devel/py-setuptools-esp-idf@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}click-esp-idf>=7<8.2:devel/py-click-esp-idf@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esptool>=5.3,1<6,1:comms/py-esptool@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-idf-kconfig>=3.11.1<3.15.1:devel/py-esp-idf-kconfig@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click>=1.9<1.10:devel/py-rich-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}construct>=2.10.70,1<2.10.71,1:devel/py-construct@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-idf-sbom>=1.5<1.5.1:devel/py-esp-idf-sbom@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}idf-drivers-gdb>=0.1.1<0.1.2:devel/py-idf-drivers-gdb@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-idf-size>=2<3:devel/py-esp-idf-size@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-idf-panic-decoder>=1.4<2:devel/py-esp-idf-panic-decoder@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-coredump>=1.18.1<2:devel/py-esp-coredump@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-idf-monitor>=1.10<2:devel/py-esp-idf-monitor@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-idf-nvs-partition-gen>=0.4<0.5:devel/py-esp-idf-nvs-partition-gen@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}idf-component-manager>=3<3.1.4:devel/py-idf-component-manager@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-idf-diag>=0.2<0.2.1:devel/py-esp-idf-diag@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}freertos-gdb>=1.0<1.0.5:devel/py-freertos-gdb@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyclang>=0.7<0.7.1:devel/py-pyclang@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}cryptography-esp-idf>=43<46.0.8:security/py-cryptography-esp-idf@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyparsing-esp-idf>=3.1<3.3:devel/py-pyparsing-esp-idf@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}packaging<26.5:devel/py-packaging@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}psutil<7.2.3:sysutils/py-psutil@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyserial>=3.5_6<3.6:comms/py-pyserial@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyelftools<0.34:devel/py-pyelftools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyyaml<6.0.5:devel/py-pyyaml@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich<15.0.1:textproc/py-rich@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}tree-sitter>=0.25<${ESP_IDF_TREE_SITTER_UPPER}:devel/py-tree-sitter@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}tree-sitter-c>=0.24<0.24.3:devel/py-tree-sitter-c@${PY_FLAVOR}

USES=		python:3.10+ ruby:run shebangfix
SHEBANG_GLOB=	*.py *.sh *.rb *.exp
SHEBANG_LANG+=	expect
expect_CMD=	${LOCALBASE}/bin/expect
ruby_CMD=	${RUBY}
# Executable scripts without file extensions, from the pinned SDK sources.
SHEBANG_FILES=	components/lwip/lwip/contrib/ports/unix/setup-tapif \
		components/openthread/openthread/script/make-pretty \
		components/openthread/openthread/script/check-core-makefiles \
		components/openthread/openthread/script/check-posix-pty \
		components/openthread/openthread/script/check-api-version \
		components/openthread/openthread/script/clang-tidy \
		components/openthread/openthread/script/check-header-guards \
		components/openthread/openthread/script/check-posix-build-cmake \
		components/openthread/openthread/script/check-arm-build \
		components/openthread/openthread/script/check-simulation-build \
		components/openthread/openthread/script/git-tool \
		components/openthread/openthread/script/check-simulation-build-cmake \
		components/openthread/openthread/script/check-iwyu-public-header \
		components/openthread/openthread/script/check-simulation-local-host \
		components/openthread/openthread/script/check-posix-build \
		components/openthread/openthread/script/check-scan-build \
		components/openthread/openthread/script/package \
		components/openthread/openthread/script/test \
		components/openthread/openthread/script/bootstrap \
		components/openthread/openthread/script/clang-format \
		components/openthread/openthread/script/check-infra-if-index-changed \
		components/openthread/openthread/script/clang-format-check \
		components/openthread/openthread/script/check-size \
		components/openthread/openthread/script/gcda-tool \
		components/openthread/openthread/script/cmake-build \
		components/openthread/openthread/tests/fuzz/oss-fuzz-build
SHEBANG_FILES+=	components/mbedtls/mbedtls/tf-psa-crypto/drivers/pqcp/mldsa-native/scripts/autogen \
		components/mbedtls/mbedtls/tf-psa-crypto/drivers/pqcp/mldsa-native/scripts/tests \
		components/mbedtls/mbedtls/tf-psa-crypto/drivers/pqcp/mldsa-native/scripts/stack \
		components/mbedtls/mbedtls/tf-psa-crypto/drivers/pqcp/mldsa-native/scripts/check-magic \
		components/mbedtls/mbedtls/tf-psa-crypto/drivers/pqcp/mldsa-native/scripts/simpasm \
		components/mbedtls/mbedtls/tf-psa-crypto/drivers/pqcp/mldsa-native/scripts/check-namespace \
		components/mbedtls/mbedtls/tf-psa-crypto/drivers/pqcp/mldsa-native/scripts/check-contracts \
		components/mbedtls/mbedtls/tf-psa-crypto/drivers/pqcp/mldsa-native/scripts/cfify
USE_GITHUB=	yes
GH_ACCOUNT=	espressif
GH_TUPLE=\
		kmackay:micro-ecc:24c60e243580c7868f4334a1ba3123481fe1aa48:sub01/components/bootloader/subproject/components/micro-ecc/micro-ecc \
		espressif:esp32-bt-lib:e4281c149690558467f75137d64bd5334076e7e1:sub02/components/bt/controller/lib_esp32 \
		espressif:esp32c2-bt-lib:6a5c0b8bfca1a2e984e89431b8ebf9b521dad5ea:sub03/components/bt/controller/lib_esp32c2/esp32c2-bt-lib \
		espressif:esp32c3-bt-lib:0a08c4b32f3666003080b662a1a61794da24ff0f:sub04/components/bt/controller/lib_esp32c3_family \
		espressif:esp32c5-bt-lib:0b5cb2d7cfb4078e951da36a695bc4fb37e52391:sub05/components/bt/controller/lib_esp32c5/esp32c5-bt-lib \
		espressif:esp32c6-bt-lib:a00f2d0a19c54b9ca31358754fbb8b9a08cbb92c:sub06/components/bt/controller/lib_esp32c6/esp32c6-bt-lib \
		espressif:esp32h2-bt-lib:71685bf7530058c468ec9e28b2eebbe71df88741:sub07/components/bt/controller/lib_esp32h2/esp32h2-bt-lib \
		espressif:esp32h4-bt-lib:670621ca1db7882375fedc42b1001eb0ee960c04:sub08/components/bt/controller/lib_esp32h4/esp32h4-bt-lib \
		espressif:esp32s31-bt-lib:461f4cbeb67ced6a8e7f3bcf377b04dd78b2adb8:sub09/components/bt/controller/lib_esp32s31/esp32s31-bt-lib \
		espressif:esp-ble-audio-lib:87b6200ba5c1daac89860348f7fce54c318a3de1:sub10/components/bt/esp_ble_audio/lib/lib \
		espressif:esp-ble-mesh-lib:8b693178d76ec2578abf46aec53c2fb895b63df7:sub11/components/bt/esp_ble_mesh/lib/lib \
		espressif:esp-nimble:544bb668add673bc8ab66877773cfa86067df1ea:sub12/components/bt/host/nimble/nimble \
		ThrowTheSwitch:CMock:eeecc49ce8af123cf8ad40efdb9673e37b56230f:sub13/components/cmock/CMock \
		espressif:esp-coex-lib:c758e7b56e0fa22177a0539796e1df59978dc322:sub14/components/esp_coex/lib \
		espressif:esp-phy-lib:20f1db053a0e6cb9f1c09d255c43bf42483041d0:sub15/components/esp_phy/lib \
		espressif:esp32-wifi-lib:ec08f0cee472c46e9e9c2c5f8180f74653e8c2dd:sub16/components/esp_wifi/lib \
		espressif:tlsf:2867f6883a12920b1969ff9624c0ab0e4185c2ce:sub17/components/heap/tlsf \
		espressif:esp-lwip:c6f2f878e7b0f86033214b85547d579be43351e3:sub18/components/lwip/lwip \
		espressif:mbedtls:ce3f3485a121c100f58f36d700cb35b060f6e866:sub19/components/mbedtls/mbedtls \
		espressif:esp-thread-lib:4dd715391cfb2cf4d06825a17294514024e4dc12:sub20/components/openthread/lib \
		espressif:openthread:43cc05a9bcf780bd758bad53d897e2d88cf8cb75:sub21/components/openthread/openthread \
		protobuf-c:protobuf-c:abc67a11c6db271bedbb9f58be85d6f4e2ea8389:sub22/components/protobuf-c/protobuf-c \
		pellepl:spiffs:ad902cadceb39d0825a97e25ecb5867641f606ba:sub23/components/spiffs/spiffs \
		ThrowTheSwitch:Unity:bf560290f6020737eafaa8b5cbd2177c3956c03f:sub24/components/unity/unity \
		ThrowTheSwitch:CException:71b47be7c950f1bf5f7e5303779fa99a16224bb6:sub25/components/cmock/CMock/vendor/c_exception \
		ThrowTheSwitch:Unity:cf949f45ca6d172a177b00da21310607b97bc7a7:sub26/components/cmock/CMock/vendor/unity \
		Mbed-TLS:mbedtls:e185d7fd85499c8ce5ca2a54f5cf8fe7dbe3f8df:sub27/components/openthread/openthread/third_party/mbedtls/repo \
		Mbed-TLS:mbedtls-framework:457996474728cb8e968ed21953b72f74d2f536b2:sub28/components/openthread/openthread/third_party/mbedtls/repo/framework

NO_BUILD=	yes
NO_ARCH=	yes
SUB_FILES=	esp-idf
SUB_LIST=	PYTHON_VER=${PYTHON_VER} IDF_SERIES=${DISTVERSION:R}
ESP_IDF_TREE_SITTER_UPPER=	0.27.1
ESP_IDF_ROM_ELF_DIR?=	${LOCALBASE}/share/esp-rom-elfs

post-extract:
	${ECHO_CMD} v${DISTVERSION} > ${WRKSRC}/version.txt

do-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/share/esp-idf
	${CP} -Rp ${WRKSRC}/. ${STAGEDIR}${PREFIX}/share/esp-idf
	${FIND} ${STAGEDIR}${PREFIX}/share/esp-idf -type d -name __pycache__ -prune -exec ${RM} -r {} +
	${MKDIR} ${STAGEDIR}${PREFIX}/share/esp-idf-bazel
	${INSTALL_DATA} ${FILESDIR}/bazel/* ${STAGEDIR}${PREFIX}/share/esp-idf-bazel
	${MKDIR} ${STAGEDIR}${PREFIX}/share/esp-idf-python/bin ${STAGEDIR}${PREFIX}/share/esp-idf-tools ${STAGEDIR}${PREFIX}/bin
	${LN} -sf ${PYTHON_CMD} ${STAGEDIR}${PREFIX}/share/esp-idf-python/bin/python
	${INSTALL_DATA} ${FILESDIR}/espidf.constraints.v6.1.txt ${STAGEDIR}${PREFIX}/share/esp-idf-tools/
	${INSTALL_SCRIPT} ${WRKDIR}/esp-idf ${STAGEDIR}${PREFIX}/bin/esp-idf

# Package metadata must not silently omit dependencies when NO_DEPENDS was used.
pre-package:
	${PYTHON_CMD} ${FILESDIR}/check-package-deps.py ${PKG_BIN} ${RUN_DEPENDS:C/.*/"&"/}

# The SDK contains thousands of versioned source and example files.  Generate
# the packing list from the staged tree, including symlinks and empty dirs.
do-test:
	${PYTHON_CMD} ${FILESDIR}/check-notice-inventory.py ${STAGEDIR}${PREFIX}/share/esp-idf ${.CURDIR}/license-notice-inventory.txt
	${PYTHON_CMD} ${FILESDIR}/check-notice-inventory.py ${STAGEDIR}${PREFIX}/share/esp-idf ${.CURDIR}/bundled-binary-inventory.txt --reject-unlisted-binaries
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/check-notice-inventory-test.py ${FILESDIR}/check-notice-inventory.py
	${PYTHON_CMD} ${FILESDIR}/check-spdx-inventory.py ${STAGEDIR}${PREFIX}/share/esp-idf ${.CURDIR}/spdx-marker-inventory.txt
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/check-spdx-inventory-test.py ${FILESDIR}/check-spdx-inventory.py
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/check-package-deps-test.py ${FILESDIR}/check-package-deps.py
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/launcher-test.py ${FILESDIR}/esp-idf.in
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/debug-exit-test.py ${STAGEDIR}${PREFIX}/share/esp-idf/tools/idf_py_actions/debug_ext.py
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/check-bazel-targets.py ${WRKSRC} ${FILESDIR}/bazel/esp_idf.bzl
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/bazel-runner-test.py ${STAGEDIR}${PREFIX}/share/esp-idf-bazel/esp_idf_runner.py
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/bazel-host-state-test.py ${STAGEDIR}${PREFIX}/share/esp-idf-bazel/host_state.py
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/rom-symbols-test.py ${WRKSRC} ${ESP_IDF_ROM_ELF_DIR}

post-install:
	@${ECHO_CMD} bin/esp-idf >> ${TMPPLIST}
	@${FIND} -s ${STAGEDIR}${PREFIX}/share/esp-idf \
	    ${STAGEDIR}${PREFIX}/share/esp-idf-bazel \
	    ${STAGEDIR}${PREFIX}/share/esp-idf-python \
	    ${STAGEDIR}${PREFIX}/share/esp-idf-tools \
	    \( -type f -o -type l \) | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,,' >> ${TMPPLIST}
	@${FIND} -s ${STAGEDIR}${PREFIX}/share/esp-idf \
	    ${STAGEDIR}${PREFIX}/share/esp-idf-bazel -type d -empty | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,@dir ,' >> ${TMPPLIST}

.include <bsd.port.pre.mk>

# The upstream constraint is lower for Python 3.10.
.if ${PYTHON_REL} < 31100
ESP_IDF_TREE_SITTER_UPPER=	0.26.2
.endif

.include <bsd.port.post.mk>
