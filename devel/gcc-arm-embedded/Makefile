PORTNAME=	gcc-arm-embedded
PORTVERSION=	${FULL_VERSION:S/.rel/r/}
PORTREVISION=	4
CATEGORIES=	devel
MASTER_SITES=	https://developer.arm.com/-/media/Files/downloads/gnu/${FULL_VERSION}/srcrel/:src
DISTFILES=	arm-gnu-toolchain-src-snapshot-${FULL_VERSION}.tar.xz:src

MAINTAINER=	lev@FreeBSD.org
COMMENT=	Complete GCC-based toolcahin for embedded ARM development
WWW=		https://developer.arm.com/Tools%20and%20Software/GNU%20Toolchain

LICENSE=	GPLv2 LGPL20 LGPL21 GPLv3 LGPL3
LICENSE_COMB=	multi

NOT_FOR_ARCHS=		arm armv6 armv7
NOT_FOR_ARCHS_REASON=	Very slow to build on emulator

BUILD_DEPENDS=	bash:shells/bash	\
		gfind:misc/findutils	\
		getopt>=0:misc/getopt

LIB_DEPENDS=	libgmp.so:math/gmp \
		libmpfr.so:math/mpfr \
		libzstd.so:archivers/zstd

FLAVORS=		default aarch64
FLAVOR?=		${FLAVORS:[1]}

aarch64_PKGNAMESUFFIX=	-aarch64
aarch64_PLIST=		${PKGDIR}/pkg-plist.aarch64

USES=		compiler:c++14-lang cpe gettext-runtime gmake iconv:wchar_t libtool:keepla makeinfo \
		shebangfix tar:xz
BINARY_ALIAS=	make=${GMAKE} getopt=${LOCALBASE}/bin/getopt

USE_GITLAB=	nodefault
GL_SITE=	https://gitlab.arm.com:tools
GL_ACCOUNT=	tooling:tools
GL_PROJECT=	gnu-devtools-for-arm:tools
GL_TAGNAME=	v1.3.0:tools

SHEBANG_FILES=		gnu-devtools-for-arm/*.sh
USE_PYTHON=		noflavors

CPE_PRODUCT=	gcc
CPE_VENDOR=	gnu
CPE_VERSION=	${GCC_VERSION}

OPTIONS_DEFINE=	APROFILE PYGDB SYMLINK
OPTIONS_DEFAULT=APROFILE PYGDB SYMLINK
APROFILE_DESC=	Add support for Cortex-A profiles (valid only for default armv7 target)
PYGDB_DESC=	Build and install python-enabled gdb in addition to standard one
SYMLINK_DESC=	Make version-independent symlink ${LOCALBASE}/${PORTNAME}${PKGNAMESUFFX}

PYGDB_USES=	python
OPTIONS_SUB=	yes

WRKSRC=		${WRKDIR}/src
NO_WRKSUBDIR=	yes

GCC_VERSION=	14.2.1
FULL_VERSION=	14.2.rel1
DIR_NAME=	${PORTNAME}${PKGNAMESUFFIX}-${FULL_VERSION}

.if ${FLAVOR:U} != aarch64
TARGET=			arm-none-eabi
NEWLIB_NANO_BUILD_OP=	--enable-newlib-nano
MULTILIB_BUILD_OP=	--config-flags-gcc=--with-multilib-list=${MULTILIBS}
.else
TARGET=			aarch64-none-elf
NEWLIB_NANO_BUILD_OP=
MULTILIB_BUILD_OP=
.endif

PLIST_SUB+=	GCC_VERSION=${GCC_VERSION} FULL_VERSION=${FULL_VERSION} TARGET=${TARGET}

.include <bsd.port.options.mk>

.if ${ARCH:Mpowerpc64*}
GMP_ABI=		ABI="mode64"
.else
GMP_ABI=
.endif

.if ${PORT_OPTIONS:MPYGDB}
PYGDB_BUILD_OPT=	--enable-gdb-with-python=${PYTHON_CMD}
.else
PYGDB_BUILD_OPT=
.endif

.if ${PORT_OPTIONS:MAPROFILE}
MULTILIBS=	aprofile,rmprofile
.else
MULTILIBS=	rmprofile
.endif

INFO_PATH=	${DIR_NAME}/share/info
INFO=		annotate as bfd binutils cpp cppinternals ctf-spec gcc gccinstall \
		gccint gdb gfortran gprof ld ldint porting sframe-spec stabs

MANDIRS=	${PREFIX}/${DIR_NAME}/share/man

.include <bsd.port.pre.mk>

post-extract:
	@${MV} ${WRKSRC}/gnu-devtools-for-arm-${GL_TAGNAME_tools} ${WRKSRC}/gnu-devtools-for-arm

do-build:
	${GMP_ABI}							\
	MAKEFLAGS=""						\
	MAKE="${GMAKE}"						\
	CC="${CC}"							\
	PYTHONDONTWRITEBYTECODE=1				\
	PATH=${WRKSRC}/gnu-devtools-for-arm:${PATH}			\
	installdir=${WRKDIR}/${DIR_NAME}				\
	LOCALBASE="${LOCALBASE}"					\
	 ${WRKSRC}/gnu-devtools-for-arm/build-baremetal-toolchain.sh 	\
		 -j ${MAKE_JOBS_NUMBER}					\
		 --builddir=${WRKDIR}/build				\
		 --target=${TARGET}					\
		 --config-flags-binutils=--with-libiconv-prefix=${LOCALBASE} \
		 --check-gdb						\
		 --with-language=fortran				\
		 ${MULTILIB_BUILD_OP}					\
		 --srcdir=${WRKSRC}					\
		 --release						\
		 --no-package						\
		 ${NEWLIB_NANO_BUILD_OP}				\
		 ${PYGDB_BUILD_OPT}					\
		 start

# It is possible to istall by script directly ${STAGEDIR}${PREFIX}/${PKGNAME}
# and avoid this step, but then `restage` will not work.
do-install:
	@cd ${WRKDIR} && ${PAX} -l -r -w ${DIR_NAME} ${STAGEDIR}${PREFIX}
	@if [ -d ${STAGEDIR}${PREFIX}/${DIR_NAME}/share/gdb/python ]; then \
		${FIND} ${STAGEDIR}${PREFIX}/${DIR_NAME}/share/gdb/python \
		    -type d -name __pycache__ -prune -exec ${RM} -r {} +; \
	fi

post-install-SYMLINK-on:
	@${LN} -s ${PORTNAME}-${FULL_VERSION} ${STAGEDIR}${PREFIX}/${PORTNAME}${PKGNAMESUFFIX}

# Exercise the Cortex-M33 C/C++ multilib and debugger used by Pico 2.
.if ${FLAVOR} == default
do-test:
	${STAGEDIR}${PREFIX}/${DIR_NAME}/bin/${TARGET}-gcc -mcpu=cortex-m33 -mthumb -c \
	    ${FILESDIR}/pico2-probe.c -o ${WRKDIR}/pico2-probe.o
	${STAGEDIR}${PREFIX}/${DIR_NAME}/bin/${TARGET}-g++ -mcpu=cortex-m33 -mthumb -specs=nosys.specs \
	    ${FILESDIR}/pico2-probe.cc -o ${WRKDIR}/pico2-probe.elf
	/usr/bin/readelf -h ${WRKDIR}/pico2-probe.o > ${WRKDIR}/pico2-probe-object-header.txt
	${GREP} -Eq 'Class:[[:space:]]+ELF32' ${WRKDIR}/pico2-probe-object-header.txt
	${GREP} -Eq 'Machine:[[:space:]]+ARM' ${WRKDIR}/pico2-probe-object-header.txt
	/usr/bin/readelf -h ${WRKDIR}/pico2-probe.elf > ${WRKDIR}/pico2-probe-elf-header.txt
	${GREP} -Eq 'Class:[[:space:]]+ELF32' ${WRKDIR}/pico2-probe-elf-header.txt
	${GREP} -Eq 'Machine:[[:space:]]+ARM' ${WRKDIR}/pico2-probe-elf-header.txt
	${STAGEDIR}${PREFIX}/${DIR_NAME}/bin/${TARGET}-gdb -batch -nx \
	    -ex 'file ${WRKDIR}/pico2-probe.elf' -ex 'info files' > ${WRKDIR}/pico2-probe-gdb.txt
	${GREP} -q 'file type elf32-littlearm' ${WRKDIR}/pico2-probe-gdb.txt
.endif

.include <bsd.port.post.mk>
