PORTNAME=	jsonschema-rs
PORTVERSION=	0.65.0
PORTREVISION=	1
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
DISTFILES=	jsonschema_rs-${PORTVERSION}${EXTRACT_SUFX}

MAINTAINER=	sunpoet@FreeBSD.org
COMMENT=	High-performance JSON Schema validator for Python
WWW=		https://github.com/Stranger6667/jsonschema/tree/master/crates/jsonschema-py \
		https://github.com/Stranger6667/jsonschema

LICENSE=	MIT

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}maturin>=1.0<2.0:devel/py-maturin@${PY_FLAVOR}

USES=		cargo python:3.10+
USE_PYTHON=	autoplist concurrent pep517

CARGO_BUILD=	no
CARGO_INSTALL=	no
CARGO_TEST=	no
WRKSRC=		${WRKDIR}/jsonschema_rs-${PORTVERSION}

# Python callback errors are transported through Rust unwinding. PEP 517
# invokes Cargo through MAKE_ENV, including on systems that enable LTO.
MAKE_ENV+=	CARGO_PROFILE_RELEASE_PANIC=unwind

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR} \
	    ${PYTHON_CMD} ${FILESDIR}/test-callback-errors.py ${STAGEDIR}

.include <bsd.port.mk>
