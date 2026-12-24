PORTNAME=	packageurl-python
DISTVERSION=	0.17.6
PORTREVISION=	1
CATEGORIES=	textproc python
MASTER_SITES=	PYPI \
		https://github.com/package-url/purl-spec/archive/:spec
DISTFILES=	${DISTNAME}${EXTRACT_SUFX} ${PURL_SPEC_REV}${EXTRACT_SUFX}:spec
DIST_SUBDIR=	packageurl-python
EXTRACT_ONLY=	${DISTNAME}${EXTRACT_SUFX}
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
DISTNAME=	packageurl_python-${DISTVERSION}

MAINTAINER=	kai@FreeBSD.org
COMMENT=	Parser and builder for package URLs (aka purl)
WWW=		https://github.com/package-url/packageurl-python

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/mit.LICENSE

BUILD_DEPENDS=	${PY_SETUPTOOLS} \
		${PYTHON_PKGNAMEPREFIX}wheel>0:devel/py-wheel@${PY_FLAVOR}

USES=		python
USE_PYTHON=	autoplist pep517 pytest

TEST_ENV=	PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR}

NO_ARCH=	yes

# Gitlink of the upstream v0.17.6 release; the PyPI archive omits it.
PURL_SPEC_REV=	c398646bb2d642ccdd43bfbf5923cf650d69dc6a

do-test:
	${MKDIR} ${WRKSRC}/spec
	${TAR} -xf ${DISTDIR}/${DIST_SUBDIR}/${PURL_SPEC_REV}${EXTRACT_SUFX} \
	    -C ${WRKSRC}/spec --strip-components 1
	cd ${WRKDIR} && ${SETENV} ${TEST_ENV} PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
	    PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m pytest -q -c /dev/null \
	    --import-mode=importlib ${WRKSRC}/tests

.include <bsd.port.mk>
