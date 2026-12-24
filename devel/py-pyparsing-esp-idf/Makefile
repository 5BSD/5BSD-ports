PORTNAME=	pyparsing-esp-idf
DISTVERSION=	3.2.5
DISTNAME=	pyparsing-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Private pyparsing for ESP-IDF Python tooling
WWW=		https://github.com/pyparsing/pyparsing

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}flit-core>=3.2<4:devel/py-flit-core@${PY_FLAVOR}
USES=		python:3.10+
USE_PYTHON=	pep517
NO_ARCH=	yes
PYTHON_DISABLE_BYTECODE=	yes

PEP517_INSTALL_CMD=	${PYTHON_CMD} -m installer --destdir ${STAGEDIR} --no-compile-bytecode --prefix ${PREFIX}/share/esp-idf-python ${BUILD_WRKSRC}/dist/pyparsing-${DISTVERSION}*.whl

do-install:
	@cd ${INSTALL_WRKSRC} && ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${PEP517_INSTALL_CMD}

post-install:
	@${FIND} -s ${STAGEDIR}${PREFIX}/share/esp-idf-python \
	    \( -type f -o -type l \) | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,,' >> ${TMPPLIST}

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PREFIX}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages ${PYTHON_CMD} -B -c 'import pyparsing as p; assert p.__version__ == "${DISTVERSION}"; assert p.Word(p.nums).parse_string("123", parse_all=True)[0] == "123"'
	cd ${WRKSRC} && ${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -c 'import sys, unittest; sys.path.insert(0, "${STAGEDIR}${PREFIX}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages"); unittest.main(module=None)' tests.test_simple_unit tests.test_unit

.include <bsd.port.mk>
