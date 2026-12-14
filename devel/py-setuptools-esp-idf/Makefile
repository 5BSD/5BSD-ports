PORTNAME=	setuptools-esp-idf
DISTVERSION=	84.2.1
DISTNAME=	setuptools-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Private setuptools for ESP-IDF Python tooling
WWW=		https://github.com/pypa/setuptools

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		python:3.10+
USE_PYTHON=	pep517
NO_ARCH=	yes
PYTHON_DISABLE_BYTECODE=	yes

# Install alongside the SDK, not over the system's setuptools package.
PEP517_INSTALL_CMD=	${PYTHON_CMD} -m installer --destdir ${STAGEDIR} --no-compile-bytecode --prefix ${PREFIX}/share/esp-idf-python ${BUILD_WRKSRC}/dist/setuptools-${DISTVERSION}*.whl

do-install:
	@cd ${INSTALL_WRKSRC} && ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${PEP517_INSTALL_CMD}

post-install:
	@${FIND} -s ${STAGEDIR}${PREFIX}/share/esp-idf-python \
	    \( -type f -o -type l \) | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,,' >> ${TMPPLIST}

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PREFIX}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages ${PYTHON_CMD} -B -c 'import setuptools; import importlib.metadata; assert setuptools.__version__ == "${DISTVERSION}"; assert importlib.metadata.version("setuptools") == "${DISTVERSION}"'
	${SETENV} PYTHONPATH=${STAGEDIR}${PREFIX}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/pep621-smoke.py ${DISTVERSION} ${WRKDIR}

.include <bsd.port.mk>
