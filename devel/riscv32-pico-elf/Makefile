PORTNAME=	riscv32-pico-elf
DISTVERSION=	2026.08.27
PORTREVISION=	1
CATEGORIES=	devel

MAINTAINER=	kory@5bsd.org
COMMENT=	Experimental native Pico 2 RISC-V cross toolchain
WWW=		https://github.com/raspberrypi/pico-sdk-tools

# Source, licenses, relocatability, package metadata and native tests are WIP.
.if !defined(PICO_RISCV_DEVELOPMENT)
IGNORE=		is an unfinished toolchain port
.endif

BUILD_DEPENDS=	bash:shells/bash \
		gawk:lang/gawk \
		gsed:textproc/gsed \
		ggrep:textproc/gnugrep \
		gfind:misc/findutils \
		gperf:devel/gperf
LIB_DEPENDS=	libgmp.so:math/gmp \
		libmpfr.so:math/mpfr \
		libmpc.so:math/mpc \
		libexpat.so:textproc/expat2 \
		libzstd.so:archivers/zstd \
		libxxhash.so:devel/xxhash \
		libdebuginfod.so:devel/elfutils

USES=		bison gettext-runtime gmake iconv:wchar_t libtool localbase:ldflags makeinfo pkgconfig python
BINARY_ALIAS=	make=${GMAKE} python3=${PYTHON_CMD}
USE_GITHUB=	yes
GH_ACCOUNT=	riscv-collab
GH_PROJECT=	riscv-gnu-toolchain
GH_TAGNAME=	d118e5335a33d4dc77fdc64e5a5223931ab422a0
GH_TUPLE=	Wren6991:gcc:72df3690ad153538c1934974f1c91a325248dd47:pico_gcc \
		Wren6991:binutils-gdb:c002e5a57f2bcc3c5e83c8fa18cbbd1eeb49ff27:pico_binutils \
		cygwin:cygwin:8ba4275b83ec27529f67e0d477611fa6d8d6e6bd:pico_newlib \
		gnutools:binutils-gdb:7adf9fa6b1ccb3c70f86cb630368b9d3dffcf3aa:pico_gdb \
		raspberrypi:pico-sdk-tools:4ddc34c32f58be6ddf4fefb966f8e7f367063db9:pico_tools

HAS_CONFIGURE=	yes
CONFIGURE_OUTSOURCE=	yes
CONFIGURE_ARGS=	--prefix=${WRKDIR}/toolchain --enable-strip --disable-linux \
		--enable-gdb --with-gcc-src=${WRKSRC_pico_gcc} \
		--with-binutils-src=${WRKSRC_pico_binutils} \
		--with-newlib-src=${WRKSRC_pico_newlib} \
		--with-gdb-src=${WRKSRC_pico_gdb} \
		--with-arch=rv32ima_zicsr_zifencei_zba_zbb_zbs_zbkb_zca_zcb_zcmp \
		--with-abi=ilp32 \
		--with-multilib-generator=rv32ima_zicsr_zifencei_zba_zbb_zbs_zbkb_zca_zcb_zcmp-ilp32--\;rv32imac_zicsr_zifencei_zba_zbb_zbs_zbkb-ilp32--\;rv32ima_zicsr_zifencei_zilsd_zba_zbb_zbs_zbkb_zbkx_zca_zcb_zclsd_zcmp_zibi-ilp32---hazard3_sim

post-patch:
	cd ${WRKSRC_pico_gcc} && ${PATCH} -p1 < ${WRKSRC_pico_tools}/packages/common/patches/gcc/0001-multilib-dirname-alias.patch

do-build:
# Let each configure select its own preprocessor, including target libgcc.
	cd ${CONFIGURE_WRKSRC} && ${SETENV} ${MAKE_ENV} MAKEFLAGS="" MAKE="${GMAKE}" CPP="" CPPFLAGS="" \
		NEWLIB_TUPLE=riscv32-pico-elf \
		CFLAGS_FOR_TARGET_EXTRA="-mstrict-align -mtune=hazard3" \
		GCC_EXTRA_CONFIGURE_FLAGS="--with-gmp=${LOCALBASE} --with-mpfr=${LOCALBASE} --with-mpc=${LOCALBASE}" \
		GDB_TARGET_FLAGS_EXTRA="--with-libiconv-prefix=${LOCALBASE} --with-python=${PYTHON_CMD}" \
		${GMAKE} -j${MAKE_JOBS_NUMBER} newlib

do-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/${PORTNAME}
	cd ${WRKDIR}/toolchain && ${PAX} -r -w -pe . ${STAGEDIR}${PREFIX}/${PORTNAME}
	${MKDIR} ${STAGEDIR}${PREFIX}/${PORTNAME}/share/licenses
	${INSTALL_DATA} ${WRKSRC_pico_gcc}/COPYING3 ${STAGEDIR}${PREFIX}/${PORTNAME}/share/licenses/GCC-COPYING3
	${INSTALL_DATA} ${WRKSRC_pico_gcc}/COPYING.RUNTIME ${STAGEDIR}${PREFIX}/${PORTNAME}/share/licenses/GCC-COPYING.RUNTIME
	${INSTALL_DATA} ${WRKSRC_pico_binutils}/COPYING3 ${STAGEDIR}${PREFIX}/${PORTNAME}/share/licenses/BINUTILS-COPYING3
	${INSTALL_DATA} ${WRKSRC_pico_gdb}/COPYING3 ${STAGEDIR}${PREFIX}/${PORTNAME}/share/licenses/GDB-COPYING3
	${INSTALL_DATA} ${WRKSRC_pico_newlib}/COPYING.NEWLIB ${STAGEDIR}${PREFIX}/${PORTNAME}/share/licenses/NEWLIB-COPYING.NEWLIB
	${INSTALL_DATA} ${WRKSRC_pico_newlib}/COPYING.LIBGLOSS ${STAGEDIR}${PREFIX}/${PORTNAME}/share/licenses/NEWLIB-COPYING.LIBGLOSS

post-stage:
	@${FIND} -s ${STAGEDIR}${PREFIX}/${PORTNAME} \( -type f -o -type l \) | \
		${SED} 's,^${STAGEDIR}${PREFIX}/,,' >> ${TMPPLIST}
	@${FIND} -s ${STAGEDIR}${PREFIX}/${PORTNAME} -type d -empty | \
		${SED} 's,^${STAGEDIR}${PREFIX}/,@dir ,' >> ${TMPPLIST}

# Do not create archives with omitted dependencies from a bypassed build.
pre-package:
	${PYTHON_CMD} ${FILESDIR}/check-runtime-deps.py ${PKG_BIN} ${LOCALBASE} \
		${RUN_DEPENDS:C/.*/"&"/} ${LIB_DEPENDS:C/.*/"&"/}

do-test:
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/check-runtime-deps-test.py \
		${FILESDIR}/check-runtime-deps.py
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/toolchain-test.py \
		${STAGEDIR}${PREFIX}/${PORTNAME}

.include <bsd.port.mk>
