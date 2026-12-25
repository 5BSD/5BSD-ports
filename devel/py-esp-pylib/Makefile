PORTNAME=	esp-pylib
DISTVERSION=	1.2.1
DISTNAME=	esp_pylib-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Shared Python utilities for Espressif tools
WWW=		https://github.com/espressif/esp-pylib

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools-esp-idf>=64:devel/py-setuptools-esp-idf@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>0:devel/py-wheel@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}rich>0:textproc/py-rich@${PY_FLAVOR}
TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pytest>0:devel/py-pytest@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click>=1.7<2:devel/py-rich-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyserial>=3.5_5:comms/py-pyserial@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}websockets>=12:devel/py-websockets@${PY_FLAVOR}

USES=		python:3.10+
USE_PYTHON=	autoplist pep517
ESP_IDF_SETUPTOOLS_PATH?=	${LOCALBASE}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages
PEP517_BUILD_CMD=	${SETENV} PYTHONPATH=${ESP_IDF_SETUPTOOLS_PATH} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m build --no-isolation --wheel ${PEP517_BUILD_CONFIG_SETTING}
NO_ARCH=	yes

do-test:
	cd ${WRKDIR} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} \
	    ${PYTHON_CMD} -m pytest -q --import-mode=importlib ${WRKSRC}/tests

.include <bsd.port.mk>
