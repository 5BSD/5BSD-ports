PORTNAME=	pdm-backend
PORTVERSION=	2.5.0
PORTREVISION=	1
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
DISTNAME=	pdm_backend-${PORTVERSION}

MAINTAINER=	sunpoet@FreeBSD.org
COMMENT=	Build backend used by PDM that supports latest packaging standards
WWW=		https://backend.pdm-project.org/ \
		https://github.com/pdm-project/pdm-backend

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

TEST_DEPENDS=	git:devel/git

USES=		python
USE_PYTHON=	autoplist concurrent pep517 pytest

NO_ARCH=	yes

# The tests/pdm tree is a namespace package and otherwise shadows the staged
# backend during pytest collection. Load the real backend before collection.
do-test:
	cd ${WRKSRC} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR} \
	    PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 \
	    GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 \
	    GIT_AUTHOR_NAME=Test GIT_AUTHOR_EMAIL=test@example.invalid \
	    GIT_COMMITTER_NAME=Test GIT_COMMITTER_EMAIL=test@example.invalid \
	    ${PYTHON_CMD} -c 'import pdm.backend.hooks.version.scm, pdm.backend.wheel, pytest; raise SystemExit(pytest.main(["-q", "-c", "/dev/null", "--import-mode=importlib", "tests"]))'

.include <bsd.port.mk>
