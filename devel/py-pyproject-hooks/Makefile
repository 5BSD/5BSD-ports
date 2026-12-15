PORTNAME=	pyproject-hooks
PORTVERSION=	1.3.3
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
DISTNAME=	pyproject_hooks-${PORTVERSION}

MAINTAINER=	sunpoet@FreeBSD.org
COMMENT=	Wrappers to call pyproject.toml-based build backend hooks
WWW=		https://pyproject-hooks.readthedocs.io/en/latest/ \
		https://github.com/pypa/pyproject-hooks

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}testpath>=0:devel/py-testpath@${PY_FLAVOR}

USES=		python:3.8+
USE_PYTHON=	allflavors autoplist concurrent pep517 pytest

NO_ARCH=	yes

TEST_WRKSRC=	${WRKDIR}
TEST_ENV=	PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR}:${WRKSRC} \
		PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
TEST_ARGS=	--import-mode=importlib ${WRKSRC}/tests

pre-test:
	cd ${TEST_WRKSRC} && ${SETENV} ${TEST_ENV} ${PYTHON_CMD} -c \
	    'import os, pyproject_hooks, sys; sys.exit(0 if os.path.commonpath((os.path.realpath(pyproject_hooks.__file__), os.path.realpath("${STAGEDIR}"))) == os.path.realpath("${STAGEDIR}") else "pyproject_hooks was not imported from the stage")'


PEP517_BUILD_CMD=	${PYTHON_CMD} -m flit_core.wheel
PEP517_BUILD_DEPEND=	${PYTHON_PKGNAMEPREFIX}flit-core>=3.11<5:devel/py-flit-core@${PY_FLAVOR}

.include <bsd.port.mk>
