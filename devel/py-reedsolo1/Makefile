PORTNAME=	reedsolo
DISTVERSION=	1.7.0
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
PKGNAMESUFFIX=	1

MAINTAINER=	kory@5bsd.org
COMMENT=	Reed-Solomon codec compatible with Espressif esptool 5
WWW=		https://github.com/tomerfiliba-org/reedsolomon

LICENSE=	MIT0 UNLICENSE
LICENSE_COMB=	dual
LICENSE_NAME_MIT0=	MIT-0 License
LICENSE_FILE_MIT0=	${WRKSRC}/LICENSE
LICENSE_FILE_UNLICENSE=	${WRKSRC}/LICENSE
LICENSE_PERMS_MIT0=	dist-mirror dist-sell pkg-mirror pkg-sell auto-accept

CONFLICTS_INSTALL=	${PYTHON_PKGNAMEPREFIX}reedsolo-[0-9]*
USES=		python
USE_PYTHON=	autoplist distutils
NO_ARCH=	yes

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} \
	    ${PYTHON_CMD} -B ${FILESDIR}/codec-test.py

.include <bsd.port.mk>
