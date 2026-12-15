PORTNAME=	platformdirs
PORTVERSION=	4.14.10
PORTREVISION=	1
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	sunpoet@FreeBSD.org
COMMENT=	Python package for determining appropriate platform-specific dirs
WWW=		https://platformdirs.readthedocs.io/en/latest/ \
		https://github.com/tox-dev/platformdirs

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}hatch-fancy-pypi-readme>=25.1:devel/py-hatch-fancy-pypi-readme@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}hatch-vcs>=0.5:devel/py-hatch-vcs@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}hatchling>=1.29:devel/py-hatchling@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}python-sbom>=0.1.2:devel/py-python-sbom@${PY_FLAVOR}

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}appdirs>0:devel/py-appdirs@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}coverage>0:devel/py-coverage@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-mock>0:devel/py-pytest-mock@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-timeout>0:devel/py-pytest-timeout@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}sqlite3>0:databases/py-sqlite3@${PY_FLAVOR}

USES=		python
USE_PYTHON=	autoplist concurrent pep517 pytest

NO_ARCH=	yes

# Preload the staged package: tests/platformdirs otherwise shadows it as a
# namespace package when pytest imports test modules.
do-test:
	cd ${WRKDIR} && ${SETENV} PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
	    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} \
	    ${PYTHON_CMD} -c 'import platformdirs, pytest; raise SystemExit(pytest.main())' \
	    -q -c /dev/null --import-mode=importlib -p pytest_mock.plugin \
	    -p pytest_timeout -p pytester -p platformdirs.pytest_plugin \
	    --timeout=30 ${WRKSRC}/tests

.include <bsd.port.mk>
