PORTNAME=	ocijail
DISTVERSION=	0.6.1.20261016
PORTREVISION=	31
CATEGORIES=	sysutils

MAINTAINER=	dfr@FreeBSD.org
COMMENT=	Experimental, proof-of-concept OCI-compatible runtime for jails
WWW=		https://github.com/dfr/ocijail

LICENSE=	BSD2CLAUSE
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		compiler:c++20-lang
USE_GITHUB=	yes
GH_ACCOUNT=	dfr
GH_TAGNAME=	d7a2e71d1dea1c22559a97dbb873c523b4431407

# Build the upstream runtime plus local resource extensions. Its two header
# dependencies are bundled in the pinned source, so no private Bazel cache
# archive or network access during compilation is required.
BUILD_WRKSRC=	${WRKSRC}/ocijail
MAKEFILE=	${FILESDIR}/Makefile.native
CXXFLAGS+=	-std=c++20 -I${WRKSRC} \
		-I${WRKDIR}/headers/CLI11-2.3.2/include \
		-I${WRKDIR}/headers/include

# The resource-domain header.  sys/rdom.h is installed by the world, and the
# ocijail build must use the one matching the kernel it runs on: the port
# builder passes the staged world include root here (build-ocijail-package.py
# --rdom-include-root) and refuses a stale header; an unset root means the
# installed system header.  The hash of the header actually used is recorded in
# ${WRKDIR}/rdom-header.sha256 for the candidate record.
RDOM_INCLUDE_ROOT?=
.if !empty(RDOM_INCLUDE_ROOT)
CXXFLAGS+=	-I${RDOM_INCLUDE_ROOT}
.endif
# Mutation-check builds only (design 6): the tests of enforcement must FAIL on a
# binary built with OCIJAIL_TEST_SKIP_RDOM_POLICY, which skips the CPU quota and
# the memory limit policy calls (E5-3: one define for both).  A build-time define and
# nothing else: no runtime switch exists, and a binary carrying the define's
# string fails the shipped-binary scan.
OCIJAIL_TEST_CXXFLAGS?=
CXXFLAGS+=	${OCIJAIL_TEST_CXXFLAGS}
MAKE_ARGS+=	CXX="${CXX}" CXXFLAGS="${CXXFLAGS}" LDFLAGS="${LDFLAGS}"
PLIST_FILES=	bin/ocijail

post-extract:
	${MKDIR} ${WRKDIR}/headers
	${TAR} -xf ${WRKSRC}/distfiles/v2.3.2.zip -C ${WRKDIR}/headers
	${TAR} -xf ${WRKSRC}/distfiles/include.zip -C ${WRKDIR}/headers

post-patch:
	${INSTALL_DATA} ${FILESDIR}/rdom/rdom_client.h ${FILESDIR}/rdom/rdom_client.cpp \
		${FILESDIR}/rdom/rdom_runtime.h ${FILESDIR}/rdom/rdom_runtime.cpp \
		${FILESDIR}/rdom/rdom_cmd.h ${FILESDIR}/rdom/rdom_cmd.cpp \
		${FILESDIR}/rdom/rdom_cpu.h \
		${FILESDIR}/rdom/rdom_apply.h ${FILESDIR}/rdom/rdom_apply.cpp \
		${WRKSRC}/ocijail/
.if !empty(RDOM_INCLUDE_ROOT)
	/sbin/sha256 -q ${RDOM_INCLUDE_ROOT}/sys/rdom.h > ${WRKDIR}/rdom-header.sha256
.endif

do-test:
	${CXX} ${CXXFLAGS} ${FILESDIR}/tests/rlimits-infinity.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-rlimits-infinity
	${WRKDIR}/test-rlimits-infinity
	${CXX} ${CXXFLAGS} ${FILESDIR}/tests/rlimits.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-rlimits
	${WRKDIR}/test-rlimits
	${CXX} ${CXXFLAGS} -ffunction-sections -fdata-sections \
		${FILESDIR}/tests/rlimits-process.cpp ${WRKSRC}/ocijail/process.cpp \
		${LDFLAGS} -Wl,--gc-sections -o ${WRKDIR}/test-rlimits-process
	${WRKDIR}/test-rlimits-process
	${CXX} ${CXXFLAGS} -ffunction-sections -fdata-sections \
		${FILESDIR}/tests/rlimits-exec.cpp ${WRKSRC}/ocijail/process.cpp \
		${LDFLAGS} -Wl,--gc-sections,--wrap=setgroups,--wrap=setgid,--wrap=setuid \
		-o ${WRKDIR}/test-rlimits-exec
	${WRKDIR}/test-rlimits-exec
	${CXX} ${CXXFLAGS} -ffunction-sections -fdata-sections \
		${FILESDIR}/tests/rlimits-pty.cpp ${WRKSRC}/ocijail/process.cpp \
		${LDFLAGS} -Wl,--gc-sections,--wrap=setgroups,--wrap=setgid,--wrap=setuid \
		-lutil -o ${WRKDIR}/test-rlimits-pty
	${WRKDIR}/test-rlimits-pty
	${CXX} ${CXXFLAGS} -ffunction-sections -fdata-sections \
		${FILESDIR}/tests/process-env.cpp ${WRKSRC}/ocijail/process.cpp \
		${LDFLAGS} -Wl,--gc-sections -o ${WRKDIR}/test-process-env
	${WRKDIR}/test-process-env
	${CXX} ${CXXFLAGS} -ffunction-sections -fdata-sections \
		${FILESDIR}/tests/process-strings.cpp ${WRKSRC}/ocijail/process.cpp \
		${LDFLAGS} -Wl,--gc-sections -o ${WRKDIR}/test-process-strings
	${WRKDIR}/test-process-strings
	${CXX} ${CXXFLAGS} ${FILESDIR}/tests/start-token.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-start-token
	${WRKDIR}/test-start-token
	${CXX} ${CXXFLAGS} ${FILESDIR}/tests/start-fifo.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-start-fifo
	${WRKDIR}/test-start-fifo
	${CXX} ${CXXFLAGS} ${FILESDIR}/tests/exec-fds.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-exec-fds
	${WRKDIR}/test-exec-fds
	${CXX} ${CXXFLAGS} ${FILESDIR}/tests/exec-fds-failures.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-exec-fds-failures
	${WRKDIR}/test-exec-fds-failures

	${CXX} ${CXXFLAGS} ${FILESDIR}/tests/wait-devfs.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-wait-devfs
	${WRKDIR}/test-wait-devfs
	${CXX} ${CXXFLAGS} ${FILESDIR}/tests/wait-devfs-inject.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-wait-devfs-inject
	${WRKDIR}/test-wait-devfs-inject

	${CXX} ${CXXFLAGS} ${FILESDIR}/tests/tmpcopyup-directory.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-tmpcopyup-directory
	${WRKDIR}/test-tmpcopyup-directory

	sh ${FILESDIR}/tests/rss-path-removed.sh ${WRKSRC}/ocijail
	${CXX} ${CXXFLAGS} -Wall -Wextra -I${FILESDIR}/tests \
		${FILESDIR}/tests/rdom-client.cpp ${WRKSRC}/ocijail/rdom_client.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-rdom-client
	${WRKDIR}/test-rdom-client
	${CXX} ${CXXFLAGS} -Wall -Wextra -I${FILESDIR}/tests \
		${FILESDIR}/tests/rdom-runtime.cpp ${WRKSRC}/ocijail/rdom_client.cpp \
		${WRKSRC}/ocijail/rdom_runtime.cpp ${LDFLAGS} -o ${WRKDIR}/test-rdom-runtime
	${WRKDIR}/test-rdom-runtime
	${CXX} ${CXXFLAGS} -Wall -Wextra -I${FILESDIR}/tests \
		${FILESDIR}/tests/rdom-apply.cpp ${WRKSRC}/ocijail/rdom_client.cpp \
		${WRKSRC}/ocijail/rdom_runtime.cpp ${WRKSRC}/ocijail/rdom_apply.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-rdom-apply
	${WRKDIR}/test-rdom-apply
	${CXX} ${CXXFLAGS} -DOCIJAIL_TEST_SKIP_RDOM_POLICY -Wall -Wextra -I${FILESDIR}/tests \
		${FILESDIR}/tests/rdom-mutation.cpp ${WRKSRC}/ocijail/rdom_client.cpp \
		${WRKSRC}/ocijail/rdom_runtime.cpp ${WRKSRC}/ocijail/rdom_apply.cpp \
		${LDFLAGS} -o ${WRKDIR}/test-rdom-mutation
	${WRKDIR}/test-rdom-mutation

do-install:
	${INSTALL_PROGRAM} ${BUILD_WRKSRC}/ocijail ${STAGEDIR}${PREFIX}/bin

.include <bsd.port.mk>
