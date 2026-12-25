PORTNAME=	quart-trio
PORTVERSION=	0.12.0
CATEGORIES=	www python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
PKGNAMESUFFIX=	012
DISTNAME=	quart_trio-${PORTVERSION}

MAINTAINER=	kory@5bsd.org
COMMENT=	Python 3.12-compatible Trio support for Quart
WWW=		https://github.com/pgjones/quart-trio

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pdm-backend>=0:devel/py-pdm-backend@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}hypercorn>=0.12.0:www/py-hypercorn@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}quart022>=0.22:www/py-quart022@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}trio>=0.19.0:net/py-trio@${PY_FLAVOR}
TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pytest>=9:devel/py-pytest@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-asyncio>0:devel/py-pytest-asyncio@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-trio>0:devel/py-pytest-trio@${PY_FLAVOR}

USES=		python:3.11-3.12
USE_PYTHON=	autoplist concurrent pep517 pytest
CONFLICTS_INSTALL=	${PYTHON_PKGNAMEPREFIX}${PORTNAME}
NO_ARCH=	yes
TEST_WRKSRC=	${WRKDIR}
TEST_ENV=	PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR}:${FILESDIR} \
		QUART_TRIO_TEST_STAGE=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR} \
		PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
TEST_ARGS=	--import-mode=importlib -p quart_trio_test_guard -p pytest_asyncio.plugin -p pytest_trio.plugin \
		-o asyncio_mode=strict ${WRKSRC}/tests

.include <bsd.port.mk>
