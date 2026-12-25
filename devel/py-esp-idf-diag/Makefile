PORTNAME=	esp-idf-diag
DISTVERSION=	0.2.0
DISTNAME=	esp_idf_diag-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Diagnostics for Espressif IoT Development Framework
WWW=		https://github.com/espressif/esp-idf-diag

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools-esp-idf>=64:devel/py-setuptools-esp-idf@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pyyaml>0:devel/py-pyyaml@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich>0:textproc/py-rich@${PY_FLAVOR}

USES=		python:3.10+
USE_PYTHON=	autoplist concurrent pep517
ESP_IDF_SETUPTOOLS_PATH?=	${LOCALBASE}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages
PEP517_BUILD_CMD=	${SETENV} PYTHONPATH=${ESP_IDF_SETUPTOOLS_PATH} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m build --no-isolation --wheel ${PEP517_BUILD_CONFIG_SETTING}
NO_ARCH=	yes

do-test:
	${MKDIR} ${WRKDIR}/test-idf
	cd ${WRKDIR} && ${SETENV} IDF_PATH=${WRKDIR}/test-idf HOME=${WRKDIR} \
	    PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} -m esp_idf_diag list > ${WRKDIR}/recipes.txt
	${GREP} -q "short name: environment" ${WRKDIR}/recipes.txt
	cd ${WRKDIR} && ${SETENV} IDF_PATH=${WRKDIR}/test-idf HOME=${WRKDIR} \
	    PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} -m esp_idf_diag check

.include <bsd.port.mk>
