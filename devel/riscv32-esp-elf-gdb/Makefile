PORTNAME=	riscv32-esp-elf-gdb
DISTVERSION=	17.1.20260402
PORTREVISION=	1
CATEGORIES=	devel

MAINTAINER=	ports@5bsd.org
COMMENT=	Espressif GDB for RISC-V microcontrollers
WWW=		https://github.com/espressif/binutils-gdb

BROKEN=		unfinished 5BSD port: see devel/esp-idf/STATUS.5BSD

LICENSE=	GPLv3
LICENSE_FILE=	${WRKSRC}/COPYING3

LIB_DEPENDS=	libexpat.so:textproc/expat2 \
		libgmp.so:math/gmp \
		libmpfr.so:math/mpfr \
		libxxhash.so:devel/xxhash \
		libzstd.so:archivers/zstd

USES=		bison compiler:c++17-lang gettext-runtime gmake iconv:wchar_t libtool makeinfo pkgconfig python:3.10+ readline
USE_GITHUB=	yes
GH_ACCOUNT=	espressif
GH_PROJECT=	binutils-gdb
GH_TAGNAME=	esp-gdb-v17.1_20260402
GNU_CONFIGURE=	yes
CONFIGURE_OUTSOURCE=	yes
CONFIGURE_ARGS=	${ICONV_CONFIGURE_ARG} --target=riscv32-esp-elf \
		--program-prefix=riscv32-esp-elf- \
		--disable-werror --disable-sim --disable-gdbserver \
		--with-python=${PYTHON_CMD} --without-guile --without-debuginfod \
		--with-system-readline --with-system-zlib \
		--datadir=${PREFIX}/share/riscv32-esp-elf-gdb \
		--infodir=${PREFIX}/share/riscv32-esp-elf-gdb/info \
		--mandir=${PREFIX}/share/riscv32-esp-elf-gdb/man
ALL_TARGET=	all-gdb
INSTALL_TARGET=	install-gdb

do-test:
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${STAGEDIR}${PREFIX}/bin/riscv32-esp-elf-gdb -nx -batch \
	    --data-directory=${STAGEDIR}${PREFIX}/share/riscv32-esp-elf-gdb/gdb \
	    -ex "set architecture riscv:rv32" \
	    -ex "python import gdb; print('GDB Python available')"
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${STAGEDIR}${PREFIX}/bin/riscv32-esp-elf-gdb -nx -batch \
	    --data-directory=${STAGEDIR}${PREFIX}/share/riscv32-esp-elf-gdb/gdb \
	    -ex "set host-charset UTF-8" -ex "show host-charset" > ${WRKDIR}/charset-test.log 2>&1
	@${GREP} -q 'host character set is "UTF-8"' ${WRKDIR}/charset-test.log

post-install:
	@${FIND} -s ${STAGEDIR}${PREFIX} \( -type f -o -type l \) \
	    ! -path "${STAGEDIR}${PREFIX}/share/licenses/*" | \
	    ${SED} -e 's,^${STAGEDIR}${PREFIX}/,,' \
	    -e '/^share\/man\//s,$$,.gz,' >> ${TMPPLIST}

.include <bsd.port.mk>
