PORTNAME=	idf-component-manager
DISTVERSION=	3.1.3
DISTNAME=	idf_component_manager-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
DISTFILES=	${DISTNAME}${EXTRACT_SUFX}
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Component manager for Espressif IoT Development Framework
WWW=		https://github.com/espressif/idf-component-manager

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools-esp-idf>=77:devel/py-setuptools-esp-idf@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}psutil>0:sysutils/py-psutil@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich>0:textproc/py-rich@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click>=1.7<2:devel/py-rich-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-pylib>=1.1.0:devel/py-esp-pylib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyparsing>=0:devel/py-pyparsing@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}ruamel.yaml>0:devel/py-ruamel.yaml@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}requests>0:www/py-requests@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}requests-file>0:www/py-requests-file@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}requests-toolbelt>0:www/py-requests-toolbelt@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}jsonref>0:devel/py-jsonref@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pydantic2>=2.7:devel/py-pydantic2@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pydantic-core>0:devel/py-pydantic-core@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pydantic-settings>0:devel/py-pydantic-settings@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pathvalidate>0:devel/py-pathvalidate@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}truststore>0:security/py-truststore@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}typing-extensions>0:devel/py-typing-extensions@${PY_FLAVOR}

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pytest>=9.0,1:devel/py-pytest@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}requests-mock>=1:www/py-requests-mock@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}jsonschema>=4:devel/py-jsonschema@${PY_FLAVOR}

USES=		python:3.10+
USE_GITHUB=	nodefault
GH_TUPLE=	espressif:idf-component-manager:5716974434a3757c556f4a32465cf3d478573334:upstreamtests
USE_PYTHON=	autoplist concurrent pep517
ESP_IDF_SETUPTOOLS_PATH?=	${LOCALBASE}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages
PEP517_BUILD_CMD=	${SETENV} PYTHONPATH=${ESP_IDF_SETUPTOOLS_PATH} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m build --no-isolation --wheel ${PEP517_BUILD_CONFIG_SETTING}
NO_ARCH=	yes

do-test:
	cd ${WRKDIR} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m pytest -q --import-mode=importlib ${WRKSRC_upstreamtests}/tests/manifest/test_env_expander.py ${WRKSRC_upstreamtests}/tests/manifest/test_manifest.py ${WRKSRC_upstreamtests}/tests/manifest/test_validator.py \
	    ${WRKSRC_upstreamtests}/tests/semver \
	    ${WRKSRC_upstreamtests}/tests/version_solver/test_basic_graph.py \
	    ${WRKSRC_upstreamtests}/tests/version_solver/test_backtracking.py \
	    ${WRKSRC_upstreamtests}/tests/version_solver/test_range.py \
	    ${WRKSRC_upstreamtests}/tests/version_solver/test_unsolvable.py \
	    ${WRKSRC_upstreamtests}/tests/version_solver/test_semver.py

.include <bsd.port.mk>
