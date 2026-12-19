PORTNAME=	openstack-setuptools
DISTVERSION=	80.9.0
DISTNAME=	setuptools-${DISTVERSION}
CATEGORIES=	openstack python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Private setuptools build backend for OpenStack ports
WWW=		https://github.com/pypa/setuptools

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}

USES=		python:3.9+
USE_PYTHON=	pep517
NO_ARCH=	yes
PYTHON_DISABLE_BYTECODE=	yes

# Keep the newer backend out of the system-wide Python site-packages.
OPENSTACK_PREFIX=	${PREFIX}/share/openstack-build/${PYTHON_VER}
PEP517_INSTALL_CMD=	${PYTHON_CMD} -m installer --destdir ${STAGEDIR} --no-compile-bytecode --prefix ${OPENSTACK_PREFIX} ${BUILD_WRKSRC}/dist/setuptools-${DISTVERSION}*.whl

do-install:
	@cd ${INSTALL_WRKSRC} && ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${PEP517_INSTALL_CMD}

post-install:
	@${FIND} -s ${STAGEDIR}${OPENSTACK_PREFIX} \
	    \( -type f -o -type l \) | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,,' >> ${TMPPLIST}

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${OPENSTACK_PREFIX}/lib/python${PYTHON_VER}/site-packages ${PYTHON_CMD} -B -c 'import importlib.metadata, setuptools; assert setuptools.__version__ == "${DISTVERSION}"; assert importlib.metadata.version("setuptools") == "${DISTVERSION}"'

.include <bsd.port.mk>
