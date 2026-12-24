PORTNAME=	urllib3
PORTVERSION=	2.8.0
PORTREVISION=	1
PORTEPOCH=	1
CATEGORIES=	net python
MASTER_SITES=	PYPI \
		https://github.com/urllib3/urllib3/releases/download/${PORTVERSION}/ \
		https://codeload.github.com/urllib3/hypercorn/tar.gz/:testserver
DISTFILES=	${DISTNAME}${EXTRACT_SUFX} ${TEST_SERVER_REV}:testserver
EXTRACT_ONLY=	${DISTNAME}${EXTRACT_SUFX}
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	python@FreeBSD.org
COMMENT=	HTTP library with thread-safe connection pooling, file post, and more
WWW=		https://urllib3.readthedocs.io/en/stable/ \
		https://github.com/urllib3/urllib3

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE.txt

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}hatch-vcs>=0.4.0<0.6.0:devel/py-hatch-vcs@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}hatchling>=1.27.0<2:devel/py-hatchling@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}setuptools-scm>=8<11:devel/py-setuptools-scm@${PY_FLAVOR}
TEST_DEPENDS=	${PY_BACKPORTS.ZSTD} \
		${PYTHON_PKGNAMEPREFIX}brotli>=1.2.0:archivers/py-brotli@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}h2>=4<5:www/py-h2@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}httpx>=0.28.1:www/py-httpx@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyopenssl>=25.0.0,1:security/py-pyopenssl@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pysocks>=1.5.6<2.0:net/py-pysocks@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest>=8.3.4:devel/py-pytest@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-socket>=0.7.0:devel/py-pytest-socket@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-timeout>=2.3.1:devel/py-pytest-timeout@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}trio>=0.27.0:net/py-trio@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}trustme>=1.2.1:security/py-trustme@${PY_FLAVOR}

USES=		cpe python
USE_PYTHON=	autoplist concurrent cryptography_test pep517 pytest

NO_ARCH=	yes
# The upstream test suite relies on this fork for ASGI TLS and transport data.
TEST_SERVER_REV=	d1719f8c1570cbd8e6a3719ffdb14a4d72880abb
TEST_WRKSRC=	${WRKDIR}
TEST_ENV=	PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR}:${WRKDIR}/hypercorn-${TEST_SERVER_REV}/src:${WRKSRC}:${FILESDIR} \
		URLLIB3_TEST_STAGE=${STAGEDIR}${PYTHON_SITELIBDIR} \
		PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
TEST_ARGS=	--import-mode=importlib -p urllib3_test_guard -p pytest_timeout \
		-p pytest_socket --timeout=120 ${WRKSRC}/test

SUB_FILES=	pkg-message

CPE_VENDOR=	python

OPTIONS_DEFINE=	BROTLI H2 SOCKS ZSTD
OPTIONS_DEFAULT=SOCKS
H2_DESC=	HTTP/2 protocol

BROTLI_RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}brotli>=1.0.9:archivers/py-brotli@${PY_FLAVOR}
H2_RUN_DEPENDS=		${PYTHON_PKGNAMEPREFIX}h2>=4<5:www/py-h2@${PY_FLAVOR}
SOCKS_RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pysocks>=1.5.6<2.0:net/py-pysocks@${PY_FLAVOR}
ZSTD_RUN_DEPENDS=	${PY_BACKPORTS.ZSTD}

pre-test:
	${TAR} -xf ${_DISTDIR}/${TEST_SERVER_REV} -C ${WRKDIR}

.include <bsd.port.pre.mk>

.if ${PYTHON_REL} < 31300
TEST_DEPENDS+=	${PYTHON_PKGNAMEPREFIX}quart022>=0.22:www/py-quart022@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}quart-trio012>=0.12:www/py-quart-trio012@${PY_FLAVOR}
.else
TEST_DEPENDS+=	${PYTHON_PKGNAMEPREFIX}quart>=0.23:www/py-quart@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}quart-trio>=0.13:www/py-quart-trio@${PY_FLAVOR}
.endif

.include <bsd.port.post.mk>
