PORTNAME=	esp-idf-size
DISTVERSION=	2.4.0
DISTNAME=	esp_idf_size-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
DISTFILES=	${DISTNAME}${EXTRACT_SUFX}
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Firmware size analysis for Espressif IoT Development Framework
WWW=		https://github.com/espressif/esp-idf-size

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools-esp-idf>=64:devel/py-setuptools-esp-idf@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}esp-pylib>=1.1.3:devel/py-esp-pylib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}click>=8<9:devel/py-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click>=1.7<2:devel/py-rich-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich>0:textproc/py-rich@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyyaml>0:devel/py-pyyaml@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}websockets>=12:devel/py-websockets@${PY_FLAVOR}

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pytest>=7:devel/py-pytest@${PY_FLAVOR}

USES=		python:3.10+
USE_GITHUB=	nodefault
GH_TUPLE=	espressif:esp-idf-size:9407617cb16959900f6e38f023aeac5a79621e61:upstreamtests \
		espressif:esp-idf-size-test:5cbc56a000d867554bddb1a62285e03759d87fa3:testartifacts
USE_PYTHON=	autoplist pep517
ESP_IDF_SETUPTOOLS_PATH?=	${LOCALBASE}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages
PEP517_BUILD_CMD=	${SETENV} PYTHONPATH=${ESP_IDF_SETUPTOOLS_PATH} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m build --no-isolation --wheel ${PEP517_BUILD_CONFIG_SETTING}
NO_ARCH=	yes

post-patch:
	cd ${WRKSRC_upstreamtests} && ${PATCH} -p0 < ${FILESDIR}/upstream-tests-offline.patch

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} -c \
	    'from esp_idf_size import mapfile; m = mapfile.MapFile("${FILESDIR}/smoke.map"); m.validate(); assert any(s["name"] == ".text" and s["size"] == 128 for s in m.sections)'

	cd ${WRKDIR} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m pytest -q --url ${WRKSRC_testartifacts} ${WRKSRC_upstreamtests}/test/test_parser.py ${WRKSRC_upstreamtests}/test/test_formats.py ${WRKSRC_upstreamtests}/test/test_memmap.py

.include <bsd.port.mk>
