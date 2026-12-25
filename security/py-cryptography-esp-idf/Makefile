PORTNAME=	cryptography-esp-idf
DISTVERSION=	46.0.7
DISTNAME=	cryptography-${DISTVERSION}
CATEGORIES=	security python
MASTER_SITES=	PYPI
DISTFILES=	${DISTNAME}${EXTRACT_SUFX}
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Private cryptography for ESP-IDF Python tooling
WWW=		https://cryptography.io/

LICENSE=	APACHE20 BSD3CLAUSE
LICENSE_COMB=	dual
LICENSE_FILE_APACHE20=	${WRKSRC}/LICENSE.APACHE
LICENSE_FILE_BSD3CLAUSE=	${WRKSRC}/LICENSE.BSD

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}cffi>=2.0:devel/py-cffi@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}maturin>=1.9.4<2:devel/py-maturin@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}setuptools>=0:devel/py-setuptools@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}cffi>=2.0:devel/py-cffi@${PY_FLAVOR}

USES=		cargo python:3.10+ ssl
USE_PYTHON=	pep517
CARGO_BUILD=	no
CARGO_INSTALL=	no
CARGO_TEST=	no
CARGO_CARGOTOML=	${WRKSRC}/src/rust/Cargo.toml
MAKE_ENV+=	${CARGO_ENV}
CFLAGS+=	-I${OPENSSLINC}
LDFLAGS+=	-L${OPENSSLLIB}
PYTHON_DISABLE_BYTECODE=	yes

CARGO_CRATES=	asn1-0.22.0 \
		asn1_derive-0.22.0 \
		autocfg-1.5.0 \
		base64-0.22.1 \
		bitflags-2.9.4 \
		cc-1.2.37 \
		cfg-if-1.0.3 \
		find-msvc-tools-0.1.1 \
		foreign-types-0.3.2 \
		foreign-types-shared-0.1.1 \
		heck-0.5.0 \
		indoc-2.0.6 \
		itoa-1.0.15 \
		libc-0.2.177 \
		memoffset-0.9.1 \
		once_cell-1.21.3 \
		openssl-0.10.74 \
		openssl-macros-0.1.1 \
		openssl-sys-0.9.110 \
		pem-3.0.5 \
		pkg-config-0.3.32 \
		portable-atomic-1.11.1 \
		proc-macro2-1.0.101 \
		pyo3-0.26.0 \
		pyo3-build-config-0.26.0 \
		pyo3-ffi-0.26.0 \
		pyo3-macros-0.26.0 \
		pyo3-macros-backend-0.26.0 \
		quote-1.0.40 \
		self_cell-1.2.0 \
		shlex-1.3.0 \
		syn-2.0.106 \
		target-lexicon-0.13.3 \
		unicode-ident-1.0.19 \
		unindent-0.2.4 \
		vcpkg-0.2.15

PEP517_INSTALL_CMD=	${PYTHON_CMD} -m installer --destdir ${STAGEDIR} --no-compile-bytecode --prefix ${PREFIX}/share/esp-idf-python ${BUILD_WRKSRC}/dist/cryptography-${DISTVERSION}*.whl

do-install:
	@cd ${INSTALL_WRKSRC} && ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${PEP517_INSTALL_CMD}

post-install:
	@${FIND} -s ${STAGEDIR}${PREFIX}/share/esp-idf-python \
	    \( -type f -o -type l \) | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,,' >> ${TMPPLIST}

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PREFIX}/share/esp-idf-python/lib/python${PYTHON_VER}/site-packages ${PYTHON_CMD} -B ${FILESDIR}/crypto-smoke.py ${DISTVERSION}

.include <bsd.port.pre.mk>
.if ${PYTHON_REL} < 31100
RUN_DEPENDS+=	${PYTHON_PKGNAMEPREFIX}typing-extensions>=4.13.2:devel/py-typing-extensions@${PY_FLAVOR}
.endif
.include <bsd.port.post.mk>
