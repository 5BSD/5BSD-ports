PORTNAME=	esp-idf-sbom
DISTVERSION=	1.5.0
DISTNAME=	esp_idf_sbom-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	SPDX SBOM generator for ESP-IDF projects
WWW=		https://github.com/espressif/esp-idf-sbom

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools-esp-idf>=64:devel/py-setuptools-esp-idf@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pyyaml>0:devel/py-pyyaml@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}schema>0:devel/py-schema@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}license-expression>0:textproc/py-license-expression@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich>0:textproc/py-rich@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyparsing>=2.2.2:devel/py-pyparsing@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-pylib>=1.1.3:devel/py-esp-pylib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click>=1.7<2:devel/py-rich-click@${PY_FLAVOR}

USES=		python:3.10+
USE_PYTHON=	autoplist concurrent pep517
ESP_IDF_SETUPTOOLS_PATH?=	${LOCALBASE}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages
PEP517_BUILD_CMD=	${SETENV} PYTHONPATH=${ESP_IDF_SETUPTOOLS_PATH} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m build --no-isolation --wheel ${PEP517_BUILD_CONFIG_SETTING}
SBOM_TEST_PYTHONPATH?=	${PYTHON_SITELIBDIR}
NO_ARCH=	yes

do-test:
	${MKDIR} ${WRKDIR}/sbom-test/good ${WRKDIR}/sbom-test/bad
	${PRINTF} 'name: test-component\nlicense: MIT\n' > ${WRKDIR}/sbom-test/good/sbom.yml
	${PRINTF} 'name: test-component\nlicense: "("\n' > ${WRKDIR}/sbom-test/bad/sbom.yml
	cd ${WRKDIR} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR}:${SBOM_TEST_PYTHONPATH} \
	    ${PYTHON_CMD} -m esp_idf_sbom --no-color --no-progress manifest validate ${WRKDIR}/sbom-test/good/sbom.yml
	@cd ${WRKDIR} && if ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR}:${SBOM_TEST_PYTHONPATH} \
	    ${PYTHON_CMD} -m esp_idf_sbom --no-color --no-progress manifest validate ${WRKDIR}/sbom-test/bad/sbom.yml > ${WRKDIR}/sbom-test/bad-result.txt 2>&1; then \
	    ${ECHO_MSG} 'invalid license expression was accepted'; exit 1; fi
	${GREP} -q 'License expression.*not valid' ${WRKDIR}/sbom-test/bad-result.txt

.include <bsd.port.mk>
