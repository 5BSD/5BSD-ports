PORTNAME=	idf-drivers-gdb
DISTVERSION=	0.1.1
DISTNAME=	idf_drivers_gdb-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	GDB commands for inspecting ESP-IDF drivers
WWW=		https://github.com/espressif/idf-drivers-gdb

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools>=42:devel/py-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>0:devel/py-wheel@${PY_FLAVOR}
TEST_DEPENDS=	${LOCALBASE}/bin/riscv32-esp-elf-gdb:devel/riscv32-esp-elf-gdb

USES=		python:3.10+
USE_PYTHON=	autoplist pep517
NO_ARCH=	yes

OPTIONS_DEFINE=	TERMIMAGE
TERMIMAGE_DESC=	Terminal framebuffer rendering with term-image
TERMIMAGE_RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}term-image>0:graphics/py-term-image@${PY_FLAVOR}

IDF_DRIVERS_GDB?=	${LOCALBASE}/bin/riscv32-esp-elf-gdb

do-test:
	${SETENV} PYTHONDONTWRITEBYTECODE=1 IDF_DRIVERS_GDB_SITE=${STAGEDIR}${PYTHON_SITELIBDIR} \
	    ${IDF_DRIVERS_GDB} -nx -batch -ex "set architecture riscv:rv32" \
	    -x ${FILESDIR}/gdb-smoke.py

.include <bsd.port.mk>
