PORTNAME=	freertos-gdb
DISTVERSION=	1.0.4
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	FreeRTOS object inspection helpers for GDB
WWW=		https://github.com/espressif/freertos-gdb

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools>=42:devel/py-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>0:devel/py-wheel@${PY_FLAVOR}
TEST_DEPENDS=	${LOCALBASE}/bin/riscv32-esp-elf-gdb:devel/riscv32-esp-elf-gdb

USES=		python:3.10+
USE_PYTHON=	autoplist pep517
NO_ARCH=	yes

FREERTOS_GDB?=	${LOCALBASE}/bin/riscv32-esp-elf-gdb

do-test:
	${SETENV} PYTHONDONTWRITEBYTECODE=1 FREERTOS_GDB_SITE=${STAGEDIR}${PYTHON_SITELIBDIR} \
	    ${FREERTOS_GDB} -nx -batch -ex "set architecture riscv:rv32" \
	    -x ${FILESDIR}/gdb-smoke.py

.include <bsd.port.mk>
