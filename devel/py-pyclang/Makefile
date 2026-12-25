PORTNAME=	pyclang
DISTVERSION=	0.7.0
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Clang-tidy runner for Espressif projects
WWW=		https://pypi.org/project/pyclang/

LICENSE=	MIT
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools>0:devel/py-setuptools@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}esp-pylib>=1.1.1:devel/py-esp-pylib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}click>=8<9:devel/py-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click>=1.7<2:devel/py-rich-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich>0:textproc/py-rich@${PY_FLAVOR}

USES=		llvm:run,noexport python:3.10+
USE_PYTHON=	autoplist concurrent pep517
NO_ARCH=	yes

post-patch:
	${REINPLACE_CMD} -e 's|%%LLVM_PREFIX%%|${LLVM_PREFIX}|g' ${WRKSRC}/pyclang/runner.py

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/tidy-smoke.py ${WRKDIR}/tidy-smoke ${LLVM_PREFIX} '${CC}'

.include <bsd.port.mk>
