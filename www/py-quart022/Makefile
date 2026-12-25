PORTNAME=	quart
PORTVERSION=	0.22.0
CATEGORIES=	www python
MASTER_SITES=	PYPI \
		https://codeload.github.com/pallets/quart/tar.gz/:tests
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
PKGNAMESUFFIX=	022
DISTFILES=	${DISTNAME}${EXTRACT_SUFX} ${TEST_REV}:tests
EXTRACT_ONLY=	${DISTNAME}${EXTRACT_SUFX}

MAINTAINER=	kory@5bsd.org
COMMENT=	Python 3.12-compatible Quart for native port testing
WWW=		https://quart.palletsprojects.com/

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE.txt

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}flit-core>=0<4:devel/py-flit-core@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}aiofiles>=0:devel/py-aiofiles@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}blinker>=1.6:devel/py-blinker@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}click>=8.0:devel/py-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}flask>=3.0:www/py-flask@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}hypercorn>=0.11.2:www/py-hypercorn@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}itsdangerous>=0:security/py-itsdangerous@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}Jinja2>=0:devel/py-Jinja2@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}markupsafe>=0:textproc/py-markupsafe@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}werkzeug>=3.0:www/py-werkzeug@${PY_FLAVOR}
TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pytest>=9:devel/py-pytest@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}hypothesis>0:devel/py-hypothesis@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-asyncio>0:devel/py-pytest-asyncio@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}python-dotenv>0:www/py-python-dotenv@${PY_FLAVOR}

USES=		python:3.11-3.12
USE_PYTHON=	autoplist concurrent pep517 pytest
CONFLICTS_INSTALL=	${PYTHON_PKGNAMEPREFIX}${PORTNAME}
NO_ARCH=	yes
TEST_REV=	8e1cc806840142fc6b962d25c276fb798df1b75e
TEST_WRKSRC=	${WRKDIR}
TEST_ENV=	PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR}:${FILESDIR} \
		QUART_TEST_STAGE=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR} \
		PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
TEST_ARGS=	--import-mode=importlib -p quart_test_guard -p pytest_asyncio.plugin \
		-p _hypothesis_pytestplugin ${WRKSRC}/tests

pre-test:
	${TAR} -xf ${_DISTDIR}/${TEST_REV} -C ${WRKSRC} --strip-components 1 quart-${TEST_REV}/tests

.include <bsd.port.mk>
