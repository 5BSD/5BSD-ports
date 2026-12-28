PORTNAME=	ocijail
DISTVERSION=	0.6.1.20261016
PORTREVISION=	33
CATEGORIES=	sysutils

MAINTAINER=	kory@5bsd.org
COMMENT=	Experimental, proof-of-concept OCI-compatible runtime for jails
WWW=		https://github.com/dfr/ocijail

LICENSE=	BSD2CLAUSE
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		compiler:c++20-lang python:test

USE_GITHUB=	yes
GH_ACCOUNT=	dfr
GH_TAGNAME=	d7a2e71d1dea1c22559a97dbb873c523b4431407

# One patch per change, see README.5BSD.  Their numbers are the order.
SERIES=		${FILESDIR}/series
EXTRA_PATCHES=	${:!/bin/ls ${SERIES}!:S,^,${SERIES}/,}

# Upstream builds with Bazel, which needs a JDK for these few files and wants
# to download its rules.  The two libraries are in the distfile.
BUILD_WRKSRC=	${WRKSRC}/ocijail
MAKEFILE=	${FILESDIR}/Makefile.native
ALL_TARGET=	ocijail
CXXFLAGS+=	-I${WRKSRC} \
		-I${WRKDIR}/headers/CLI11-2.3.2/include \
		-I${WRKDIR}/headers/include
# A limit which can't be enforced is an error unless --limit-policy=warn is
# given.  Upstream's default is a warning.
CXXFLAGS+=	-DOCIJAIL_LIMIT_POLICY=REFUSE

PLIST_FILES=	bin/ocijail

# Where the sys/rdom.h of the kernel to run on is, if not in the system's
# headers.  Without this file ocijail has no resource domains.
RDOM_INCLUDE_ROOT?=
.if !empty(RDOM_INCLUDE_ROOT)
CXXFLAGS+=	-I${RDOM_INCLUDE_ROOT}
MAKE_ARGS+=	RDOM_INCLUDE_DIR=${RDOM_INCLUDE_ROOT}
.endif

post-extract:
	@${MKDIR} ${WRKDIR}/headers
	@${TAR} -xf ${WRKSRC}/distfiles/v2.3.2.zip -C ${WRKDIR}/headers
	@${TAR} -xf ${WRKSRC}/distfiles/include.zip -C ${WRKDIR}/headers

post-patch:
	@${CP} ${FILESDIR}/rdom/*.cpp ${FILESDIR}/rdom/*.h ${WRKSRC}/ocijail
	@${MV} ${WRKSRC}/ocijail/rdom_limits_test.cpp ${WRKSRC}/test
	@${CP} ${FILESDIR}/rdom/rdom_test.py ${WRKSRC}/test

do-install:
	${INSTALL_PROGRAM} ${BUILD_WRKSRC}/ocijail ${STAGEDIR}${PREFIX}/bin

# Upstream's tests.  Those which run containers need root and leave the machine
# alone only if nothing goes wrong, so they are not run unless asked for with
# OCIJAIL_TEST_ROOT, as the guest test does.
TEST_PROGRAMS=	create_test exec_test
.if defined(OCIJAIL_TEST_ROOT)
TEST_PROGRAMS+=	run_test rdom_test
.endif

do-test:
	${CC} ${CFLAGS} -o ${WRKDIR}/with_subreaper ${WRKSRC}/test/with_subreaper.c
	cd ${WRKSRC} && ${CXX} -std=c++20 ${CXXFLAGS} -o ${WRKDIR}/process_info_test \
		test/process_info_test.cpp ocijail/process_info.cpp
	${WRKDIR}/process_info_test
.if exists(${RDOM_INCLUDE_ROOT:U/usr/include:S,^$,/usr/include,}/sys/rdom.h)
	cd ${WRKSRC} && ${CXX} -std=c++20 ${CXXFLAGS} -ffunction-sections -fdata-sections \
		-Wl,--gc-sections -o ${WRKDIR}/rdom_limits_test \
		test/rdom_limits_test.cpp ocijail/resources.cpp -lutil -lmd
	${WRKDIR}/rdom_limits_test
.endif
.for t in ${TEST_PROGRAMS}
	cd ${WRKSRC} && ${WRKDIR}/with_subreaper ${PYTHON_CMD} test/${t}.py -v
.endfor

.include <bsd.port.mk>
