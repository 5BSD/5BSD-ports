PORTNAME=	click-esp-idf
DISTVERSION=	8.1.8
DISTNAME=	click-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Private Click for ESP-IDF Python tooling
WWW=		https://github.com/pallets/click

LICENSE=	BSD3CLAUSE
LICENSE_FILE=	${WRKSRC}/LICENSE.txt

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}flit-core>=3.2<4:devel/py-flit-core@${PY_FLAVOR}
TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pytest>=9:devel/py-pytest@${PY_FLAVOR}
USES=		python:3.10+
USE_PYTHON=	pep517
NO_ARCH=	yes
PYTHON_DISABLE_BYTECODE=	yes

PEP517_INSTALL_CMD=	${PYTHON_CMD} -m installer --destdir ${STAGEDIR} --no-compile-bytecode --prefix ${PREFIX}/share/esp-idf-python ${BUILD_WRKSRC}/dist/click-${DISTVERSION}*.whl

do-install:
	@cd ${INSTALL_WRKSRC} && ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${PEP517_INSTALL_CMD}

post-install:
	@${FIND} -s ${STAGEDIR}${PREFIX}/share/esp-idf-python \
	    \( -type f -o -type l \) | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,,' >> ${TMPPLIST}

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PREFIX}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages ${PYTHON_CMD} -B -c 'import click; from click.testing import CliRunner; assert click.__version__ == "${DISTVERSION}"; assert CliRunner().invoke(click.Command("hello", callback=lambda: click.echo("5BSD"))).output == "5BSD\n"'

	cd ${WRKSRC} && ${SETENV} PYTHONPATH=${STAGEDIR}${PREFIX}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m pytest -q --import-mode=importlib -o "filterwarnings=ignore::pytest.PytestRemovedIn10Warning" tests

.include <bsd.port.mk>
