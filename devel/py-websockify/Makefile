PORTNAME=	websockify
PORTVERSION=	0.13.0
PORTREVISION=	3
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	sunpoet@FreeBSD.org
COMMENT=	WebSockets support for any application/server
WWW=		https://github.com/novnc/websockify

LICENSE=	LGPL3

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools>=0:devel/py-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}jwcrypto>=0:security/py-jwcrypto@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}redis>=0:databases/py-redis@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}requests>=0:www/py-requests@${PY_FLAVOR}

USES=		python
USE_PYTHON=	autoplist concurrent pep517

NO_ARCH=	yes

# NumPy is an option, off by default: it only makes the unmasking of HyBi
# frames faster (websocket.py), and needs gfortran (lang/gcc14) at build and run
# time.  setup.py names it as a requirement; the README says to edit that out.
OPTIONS_DEFINE=		NUMPY
NUMPY_DESC=		Faster WebSocket frame unmasking with NumPy
NUMPY_RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}numpy>=0,1:math/py-numpy@${PY_FLAVOR}

post-patch-NUMPY-off:
	@${REINPLACE_CMD} "s/'numpy', 'requests'/'requests'/" ${WRKSRC}/setup.py

.include <bsd.port.mk>
