PORTNAME=	mdit-py-plugins
PORTVERSION=	0.7.0
PORTREVISION=	1
CATEGORIES=	textproc python
MASTER_SITES=	PYPI \
		https://github.com/executablebooks/mdit-py-plugins/archive/refs/tags/:tests
DISTFILES=	${DISTNAME}${EXTRACT_SUFX} v${PORTVERSION}${EXTRACT_SUFX}:tests
DIST_SUBDIR=	mdit-py-plugins
EXTRACT_ONLY=	${DISTNAME}${EXTRACT_SUFX}
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
DISTNAME=	mdit_py_plugins-${PORTVERSION}

MAINTAINER=	sunpoet@FreeBSD.org
COMMENT=	Collection of plugins for markdown-it-py
WWW=		https://github.com/executablebooks/mdit-py-plugins

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}flit-core>=3.4<4:devel/py-flit-core@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}markdown-it-py>=3.0.0<5.0.0:textproc/py-markdown-it-py@${PY_FLAVOR}

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}linkify-it-py>=1<3:textproc/py-linkify-it-py@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-datadir>=1.7:devel/py-pytest-datadir@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-regressions>0:devel/py-pytest-regressions@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-timeout>0:devel/py-pytest-timeout@${PY_FLAVOR}

USES=		python
USE_PYTHON=	autoplist concurrent pep517 pytest

NO_ARCH=	yes

do-test:
	${MKDIR} ${WRKDIR}/upstream-tests
	${TAR} -xf ${DISTDIR}/${DIST_SUBDIR}/v${PORTVERSION}${EXTRACT_SUFX} \
	    -C ${WRKDIR}/upstream-tests --strip-components 1
	cd ${WRKDIR} && ${SETENV} PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
	    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} \
	    ${PYTHON_CMD} -m pytest -q -c /dev/null --import-mode=importlib \
	    -p pytest_datadir.plugin -p pytest_regressions.plugin -p pytest_timeout \
	    --timeout=10 ${WRKDIR}/upstream-tests/tests

.include <bsd.port.mk>
