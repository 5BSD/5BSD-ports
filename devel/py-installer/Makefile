PORTNAME=	installer
PORTVERSION=	1.1.0
PORTREVISION=	1
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	sunpoet@FreeBSD.org
COMMENT=	Library for installing Python wheels
WWW=		https://installer.pypa.io/en/stable/ \
		https://github.com/pypa/installer

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		python
USE_PYTHON=	allflavors autoplist concurrent pep517 pytest

MAKE_ENV=	PYTHONPATH=${WRKSRC}/src
NO_ARCH=	yes

PEP517_BUILD_CMD=	${PYTHON_CMD} -m flit_core.wheel
PEP517_BUILD_DEPEND=	${PYTHON_PKGNAMEPREFIX}flit-core>=3.11<5:devel/py-flit-core@${PY_FLAVOR}
PEP517_INSTALL_DEPEND=	# empty

do-test:
	cd ${WRKDIR} && ${SETENV} PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
	    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} \
	    ${PYTHON_CMD} -m pytest -q -c /dev/null --import-mode=importlib ${WRKSRC}/tests

.include <bsd.port.mk>
