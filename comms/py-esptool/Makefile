PORTNAME=	esptool
DISTVERSIONPREFIX=	v
DISTVERSION=	5.3.1
PORTREVISION=	2
PORTEPOCH=	1
CATEGORIES=	comms python
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	leres@FreeBSD.org
COMMENT=	Utility to communicate with Espressif ESP8266 & ESP32 chips
WWW=		https://github.com/espressif/esptool

LICENSE=	GPLv2+
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools-esp-idf>=64:devel/py-setuptools-esp-idf@${PY_FLAVOR}
# Upstream excludes 4.2.0; require the fixed series so package dependency
# resolution cannot select that broken release.
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}bitstring>=4.2.1:devel/py-bitstring@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}click>=3<9:devel/py-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}intelhex>0:devel/py-intelhex@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyserial>=3.5_6:comms/py-pyserial@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyyaml>=5.1:devel/py-pyyaml@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}reedsolo1>=1.5.3<1.8:devel/py-reedsolo1@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click<2:devel/py-rich-click@${PY_FLAVOR}
TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pyelftools>0:devel/py-pyelftools@${PY_FLAVOR}

USES=		cpe python:3.10+
CPE_VENDOR=	espressif
USE_GITHUB=	yes
USE_PYTHON=	autoplist concurrent cryptography pep517 pytest
ESP_IDF_SETUPTOOLS_PATH?=	${LOCALBASE}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages
PEP517_BUILD_CMD=	${SETENV} PYTHONPATH=${ESP_IDF_SETUPTOOLS_PATH} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m build --no-isolation --wheel ${PEP517_BUILD_CONFIG_SETTING}

GH_ACCOUNT=	espressif
NO_ARCH=	yes

# test/test_espefuse_host.py calls the python command
# through subprocess Popen(), create an alias for it.
BINARY_ALIAS=	python=${PYTHON_CMD}
TEST_ENV=	${MAKE_ENV} \
		PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR}
TEST_ENV+=	CRYPTOGRAPHY_OPENSSL_NO_LEGACY=1
ESPTOOL_BAUDRATE?=	115200
ESPTOOL_CHIP?=		esp32c3
ESPTOOL_SERIALPORT?=	/dev/cuaU0

.if defined(ESPTOOL_HARDWARE_TEST)
pre-test:
	@test -c "${ESPTOOL_SERIALPORT}" || { \
	    ${ECHO_MSG} "ESPTOOL_HARDWARE_TEST requires a serial device: ${ESPTOOL_SERIALPORT}"; \
	    exit 1; \
	}
.endif

do-test:
	${SETENV} ${TEST_ENV} ${STAGEDIR}${PREFIX}/bin/esptool-${PYTHON_VER} version > ${WRKDIR}/esptool-version.txt
	${GREP} -qx '${DISTVERSION}' ${WRKDIR}/esptool-version.txt
	cd ${WRKDIR} && ${SETENV} ${TEST_ENV} ${PYTHON_CMD} ${FILESDIR}/serial-pty-test.py
	cd ${WRKDIR} && ${SETENV} ${TEST_ENV} ${PYTHON_CMD} ${FILESDIR}/serial-detect-pty-test.py
	cd ${WRKDIR} && ${SETENV} ${TEST_ENV} ${PYTHON_CMD} ${FILESDIR}/flash-args-test.py \
	    ${STAGEDIR}${PREFIX}/bin/esptool-${PYTHON_VER} ${WRKSRC}/test/images
	@set -e; cd ${TEST_WRKSRC}; for test in \
		test/test_imagegen.py \
		test/test_espsecure.py \
		test/test_merge_bin.py \
		test/test_image_info.py \
		test/test_port_sorting.py \
		test/test_logger.py \
		test/test_stub_plugin.py \
		test/test_nand_cmds.py \
		test/test_modules.py; \
		do ${SETENV} ${TEST_ENV} ${PYTHON_CMD} -m pytest $${test}; done
	@set -e; cd ${TEST_WRKSRC}; for chip in \
		esp32 esp32c2 esp32c3 esp32c5 esp32c6 esp32c61 esp32e22 \
		esp32h2 esp32h21 esp32h4 esp32p4 esp32s2 esp32s3 esp32s31; \
		do ${SETENV} ${TEST_ENV} ${PYTHON_CMD} -m pytest \
		test/test_espefuse.py --chip $${chip}; done
.if defined(ESPTOOL_HARDWARE_TEST)
	@cd ${TEST_WRKSRC} && ${SETENV} ${TEST_ENV} \
		${PYTHON_CMD} -m pytest test/test_esptool.py \
		--port ${ESPTOOL_SERIALPORT} \
		--chip ${ESPTOOL_CHIP} \
		--baud ${ESPTOOL_BAUDRATE}
.endif

.include <bsd.port.mk>
