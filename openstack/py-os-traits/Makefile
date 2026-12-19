PORTNAME=	os-traits
PORTVERSION=	3.9.0
CATEGORIES=	openstack devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
DISTNAME=	os_traits-${PORTVERSION}

MAINTAINER=	chuck@tuffli.net
COMMENT=	OpenStack standardized trait strings
WWW=		https://docs.openstack.org/os-traits/latest/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=5.7.0:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}setuptools>=61.0.0:devel/py-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=3.0.0:devel/py-pbr@${PY_FLAVOR}

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}oslotest>=0:devel/py-oslotest@${PY_FLAVOR}

USES=		python:3.9+
USE_PYTHON=	autoplist concurrent pep517
NO_ARCH=	yes

do-test:
	@cd ${WRKDIR} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} -m unittest discover -s ${STAGEDIR}${PYTHON_SITELIBDIR}/os_traits/tests -t ${STAGEDIR}${PYTHON_SITELIBDIR}

.include <bsd.port.mk>
