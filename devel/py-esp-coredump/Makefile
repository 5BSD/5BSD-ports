PORTNAME=	esp-coredump
DISTVERSION=	1.18.1
DISTNAME=	esp_coredump-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
DISTFILES=	${DISTNAME}${EXTRACT_SUFX}
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Core dump processing for Espressif microcontrollers
WWW=		https://github.com/espressif/esp-coredump

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools-esp-idf>=64:devel/py-setuptools-esp-idf@${PY_FLAVOR}
# construct and esptool both carry PORTEPOCH=1.
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}construct>=2.10,1<2.10.71,1:devel/py-construct@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pygdbmi>=0.9.0.2:devel/py-pygdbmi@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esptool>=5.3,1<6,1:comms/py-esptool@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-pylib>=1.1.4:devel/py-esp-pylib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}click>=8<9:devel/py-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click>=1.7<2:devel/py-rich-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich>0:textproc/py-rich@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}websockets>=12:devel/py-websockets@${PY_FLAVOR}

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pytest>=7:devel/py-pytest@${PY_FLAVOR} \
		${LOCALBASE}/bin/riscv32-esp-elf-gdb:devel/riscv32-esp-elf-gdb

USES=		python:3.10+
USE_GITHUB=	nodefault
GH_TUPLE=	espressif:esp-coredump:fd32d46910be7ff498cddb903444aa500a9b52c0:upstreamtests
USE_PYTHON=	autoplist concurrent pep517
ESP_IDF_SETUPTOOLS_PATH?=	${LOCALBASE}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages
PEP517_BUILD_CMD=	${SETENV} PYTHONPATH=${ESP_IDF_SETUPTOOLS_PATH} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m build --no-isolation --wheel ${PEP517_BUILD_CONFIG_SETTING}
NO_ARCH=	yes
ESPCOREDUMP_GDB?=	${LOCALBASE}/bin/riscv32-esp-elf-gdb

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} ${FILESDIR}/riscv-smoke.py
	cd ${WRKDIR} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m pytest -q --import-mode=importlib ${WRKSRC_upstreamtests}/tests/test_espcoredump.py::TestRiscvExcFrameCsrs ${WRKSRC_upstreamtests}/tests/test_espcoredump.py::TestESPCoreDumpFileLoader::test_create_corefile\[esp32c3\] ${WRKSRC_upstreamtests}/tests/test_espcoredump.py::TestESPCoreDumpFileLoader::test_create_corefile\[esp32c6\] ${WRKSRC_upstreamtests}/tests/test_espcoredump.py::TestESPCoreDumpFileLoader::test_create_corefile\[esp32p4\]

	cd ${WRKDIR} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} \
	    ${PYTHON_CMD} ${FILESDIR}/gdb-coredump-test.py ${WRKSRC_upstreamtests}/tests ${ESPCOREDUMP_GDB}

.include <bsd.port.mk>
