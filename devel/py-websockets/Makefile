PORTNAME=	websockets
PORTVERSION=	17.4
PORTREVISION=	2
CATEGORIES=	devel python
MASTER_SITES=	PYPI \
		https://github.com/python-websockets/websockets/archive/refs/tags/:tests
DISTFILES=	${DISTNAME}${EXTRACT_SUFX} ${PORTVERSION}${EXTRACT_SUFX}:tests
DIST_SUBDIR=	python-websockets
EXTRACT_ONLY=	${DISTNAME}${EXTRACT_SUFX}
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ehaupt@FreeBSD.org
COMMENT=	Implementation of the WebSocket Protocol (RFC 6455 and 7692)
WWW=		https://pypi.org/project/websockets/ \
		https://github.com/python-websockets/websockets

LICENSE=	BSD3CLAUSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools>=39.2.0:devel/py-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}

USES=		cpe python
CPE_VENDOR=	${PORTNAME}_project
USE_PYTHON=	autoplist pep517

do-test:
	${MKDIR} ${WRKDIR}/upstream-tests
	${TAR} -xf ${DISTDIR}/${DIST_SUBDIR}/${PORTVERSION}${EXTRACT_SUFX} \
	    -C ${WRKDIR}/upstream-tests --strip-components 1
	cd ${WRKDIR}/upstream-tests && ${SETENV} \
	    PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} PYTHONDONTWRITEBYTECODE=1 \
	    ${PYTHON_CMD} -m unittest tests.test_frames tests.test_headers \
	    tests.test_http11 tests.test_protocol tests.test_uri tests.test_datastructures

post-install:
	@${STRIP_CMD} ${STAGEDIR}${PYTHON_SITELIBDIR}/websockets/speedups*.so

.include <bsd.port.mk>
