PORTNAME=	build
PORTVERSION=	1.6.1
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	sunpoet@FreeBSD.org
COMMENT=	Simple, correct Python build frontend
WWW=		https://build.pypa.io/en/stable/ \
		https://github.com/pypa/build

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}packaging>=24.0:devel/py-packaging@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyproject-hooks>=0:devel/py-pyproject-hooks@${PY_FLAVOR} \
		${PY_TOMLI}
TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}filelock>=3.20.1:sysutils/py-filelock@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pip>=22.3:devel/py-pip@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-mock>=3.7:devel/py-pytest-mock@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pytest-rerunfailures>=10.2:devel/py-pytest-rerunfailures@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}setuptools-esp-idf>=67.8:devel/py-setuptools-esp-idf@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}setuptools-scm>=6.4.2:devel/py-setuptools-scm@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}virtualenv>=20.36.1:devel/py-virtualenv@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0.38.1:devel/py-wheel@${PY_FLAVOR}

USES=		python:3.10+
USE_PYTHON=	allflavors autoplist concurrent pep517 pytest

NO_ARCH=	yes

TEST_ENV=	PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR}:${WRKSRC}/tests:${LOCALBASE}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages \
		PY_BUILD_TEST_ENTRYPOINT=${STAGEDIR}${PREFIX}/bin/pyproject-build-${PYTHON_VER} \
		PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
TEST_ARGS=	--import-mode=importlib --run-integration -p pytest_mock -p pytest_rerunfailures

# The network-marked integration cases download upstream projects.
.if !defined(PY_BUILD_NETWORK_TESTS)
TEST_ENV+=	PIP_NO_INDEX=1
TEST_ARGS+=	-m 'not network'
.endif

post-patch:
	${RM} ${WRKSRC}/tests/conftest.py.orig \
	    ${WRKSRC}/tests/test_integration.py.orig \
	    ${WRKSRC}/tests/test_projectbuilder.py.orig

pre-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR} ${PYTHON_CMD} -c \
	    'import build, pathlib, sys; sys.exit(0 if pathlib.Path(build.__file__).resolve().is_relative_to(pathlib.Path("${STAGEDIR}").resolve()) else "build was not imported from the stage")'
	@test -x ${STAGEDIR}${PREFIX}/bin/pyproject-build-${PYTHON_VER}
	${SETENV} ${TEST_ENV} ${PYTHON_CMD} ${STAGEDIR}${PREFIX}/bin/pyproject-build-${PYTHON_VER} --version > ${WRKDIR}/build-version.txt
	${GREP} -q '^build ${PORTVERSION} ' ${WRKDIR}/build-version.txt

PEP517_BUILD_CMD=	${PYTHON_CMD} -m flit_core.wheel
PEP517_BUILD_DEPEND=	${PYTHON_PKGNAMEPREFIX}flit-core>=3.11:devel/py-flit-core@${PY_FLAVOR}

#OPTIONS_DEFINE=	VIRTUALENV
#VIRTUALENV_DESC=	Use virtualenv for isolation

#VIRTUALENV_RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}virtualenv>=20.36.1:devel/py-virtualenv@${PY_FLAVOR}

.include <bsd.port.mk>
