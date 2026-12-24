PORTNAME=	esp-idf-monitor
DISTVERSION=	1.11.0
DISTNAME=	esp_idf_monitor-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
DISTFILES=	${DISTNAME}${EXTRACT_SUFX}
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Serial monitor for Espressif IoT Development Framework
WWW=		https://github.com/espressif/esp-idf-monitor

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools-esp-idf>=64:devel/py-setuptools-esp-idf@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pyserial>=3.5_5:comms/py-pyserial@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-coredump>=1.18.1<2:devel/py-esp-coredump@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-idf-panic-decoder>=1.4<2:devel/py-esp-idf-panic-decoder@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyelftools>0:devel/py-pyelftools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-pylib>=1.1.1:devel/py-esp-pylib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}click>=8<9:devel/py-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click>=1.7<2:devel/py-rich-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich>0:textproc/py-rich@${PY_FLAVOR}

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pytest>=7:devel/py-pytest@${PY_FLAVOR}

USES=		python:3.10+
USE_GITHUB=	nodefault
GH_TUPLE=	espressif:esp-idf-monitor:cb07ce24fdd81622f4559801d1a86e251afc7e0a:upstreamtests
USE_PYTHON=	autoplist concurrent pep517
ESP_IDF_SETUPTOOLS_PATH?=	${LOCALBASE}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages
PEP517_BUILD_CMD=	${SETENV} PYTHONPATH=${ESP_IDF_SETUPTOOLS_PATH} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m build --no-isolation --wheel ${PEP517_BUILD_CONFIG_SETTING}
NO_ARCH=	yes

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} ${FILESDIR}/monitor-smoke.py
	cd ${WRKDIR} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m pytest -q --import-mode=importlib ${WRKSRC_upstreamtests}/test/host_test/test_monitor.py::TestCommandReader ${WRKSRC_upstreamtests}/test/host_test/test_monitor.py::TestCommandStreamMode \
	    ${WRKSRC_upstreamtests}/test/host_test/test_monitor.py::TestCStyleConversion \
	    ${WRKSRC_upstreamtests}/test/host_test/test_monitor.py::TestEmbeddedMonitorCommands \
	    ${WRKSRC_upstreamtests}/test/host_test/test_monitor.py::TestLogger \
	    ${WRKSRC_upstreamtests}/test/host_test/test_monitor.py::TestFlashAllCommands \
	    ${WRKSRC_upstreamtests}/test/host_test/test_monitor.py::TestTagKeyEncoding

.include <bsd.port.mk>
