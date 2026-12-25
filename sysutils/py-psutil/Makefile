PORTNAME=	psutil
PORTVERSION=	7.2.2
PORTREVISION=	4
CATEGORIES=	sysutils python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	sunpoet@FreeBSD.org
COMMENT=	Process utilities module for Python
WWW=		https://psutil.readthedocs.io/en/latest/ \
		https://github.com/giampaolo/psutil

LICENSE=	BSD3CLAUSE
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools>=43:devel/py-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}

USES=		cpe python
USE_PYTHON=	autoplist concurrent pep517 pytest

LDFLAGS+=	-lutil

CPE_VENDOR=	psutil_project

do-test:
	${CC} ${CFLAGS} -fPIC -shared ${FILESDIR}/test-freebsd-sysctl.c -o ${WRKDIR}/test-freebsd-sysctl.so
	${PYTHON_CMD} ${FILESDIR}/test-freebsd-sysctl.py ${WRKDIR}/test-freebsd-sysctl.so ${STAGEDIR}${PYTHON_SITELIBDIR}
	cd ${WRKDIR} && ${SETENV} PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} -m pytest -q -c /dev/null --import-mode=importlib ${WRKSRC}/tests/test_bsd.py

post-install:
	${FIND} ${STAGEDIR}${PYTHON_SITELIBDIR} -name '*.so' -exec ${STRIP_CMD} {} +

.include <bsd.port.mk>
