PORTNAME=	envoy
DISTVERSION=	1.40.2
DISTVERSIONPREFIX=	v
CATEGORIES=	www

# Git revision recorded in the release archive's pax comment. Envoy also
# uses this hexadecimal revision for the ELF build ID.
ENVOY_SOURCE_REVISION=	b2d89e0ae53916f28770771fbdd49c5c99c5c5a2

MAINTAINER=	kory@5bsd.org
COMMENT=	Edge and service proxy for cloud-native applications
WWW=		https://www.envoyproxy.io/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

ONLY_FOR_ARCHS=	amd64
ONLY_FOR_ARCHS_REASON=	only amd64 is built and tested, and the dependency list has the amd64 Go toolchain

BUILD_DEPENDS=	bazel9>=9.3.3:devel/bazel9 \
		bash:shells/bash \
		go-yq>=4.54.3:textproc/go-yq

USES=		compiler:c++20-lang cpe java:build python:build
# As devel/bazel9: Bazel runs on, and builds its Java tools with, this JDK.
JAVA_VERSION=	21
CPE_VENDOR=	${PORTNAME}proxy
USE_GITHUB=	yes
GH_ACCOUNT=	envoyproxy
USE_RC_SUBR=	envoy

# Everything Bazel's repository rules read is a distfile with a distinfo
# entry.  Makefile.bazeldeps and files/bazel-inputs.manifest are generated
# together by files/bazel-deps-gen.py; see README.5BSD.
BAZEL_DIST_SUBDIR=	envoy-bazel
EXTRACT_ONLY=	${DISTFILE_DEFAULT}
BAZEL_YQ_BIN?=	${LOCALBASE}/bin/yq
BAZEL_REPOSITORY_CACHE=	${WRKDIR}/bazel-repository-cache
BAZEL_GOPROXY=	${WRKDIR}/goproxy

USERS=		envoy
GROUPS=		envoy

SUB_FILES=	pkg-message
SUB_LIST=	ENVOY_USER=${USERS} ENVOY_GROUP=${GROUPS} PREFIX=${PREFIX}

PLIST_FILES=	bin/envoy "@sample etc/envoy/envoy.yaml.sample"
PORTDOCS=	README.5BSD
OPTIONS_DEFINE=	DOCS

# Bazel tree artifacts have read-only directories even in an unprivileged
# build. Restore owner write access so the ports clean target can remove them.
pre-clean:
	@if [ -d ${WRKDIR} ]; then \
		${FIND} ${WRKDIR} -type d -exec ${CHMOD} u+w {} +; \
	fi

# The repository cache and the Go module proxy are copies of checksummed
# distfiles.  Bazel is never given ${DISTDIR}.
post-extract:
	@${ECHO_CMD} ${ENVOY_SOURCE_REVISION} > ${WRKSRC}/SOURCE_VERSION
	${SH} ${FILESDIR}/bazel-seed.sh ${FILESDIR}/bazel-inputs.manifest \
		${DISTDIR}/${BAZEL_DIST_SUBDIR} ${BAZEL_REPOSITORY_CACHE} \
		${BAZEL_GOPROXY}

post-patch:
	${REINPLACE_CMD} -e 's|%%PYTHON_CMD%%|${PYTHON_CMD}|' \
		${WRKSRC}/bazel/freebsd/BUILD

# Bazel's own downloader is disabled.  Two repository rules reach the network
# by other means and are pointed away from it: gazelle's fetch_repo runs
# "go mod download" (GOPROXY names the proxy seeded from distfiles), and
# aspect_tools_telemetry posts a usage report with curl unless DO_NOT_TRACK
# is set.  The v8 archive has non-ASCII file names, hence the UTF-8 locale.
do-build:
	@${MKDIR} ${WRKDIR}/bazel-home ${WRKDIR}/bazel-root
	cd ${WRKSRC} && ${SETENV} HOME=${WRKDIR}/bazel-home \
		LANG=C.UTF-8 LC_ALL=C.UTF-8 DO_NOT_TRACK=1 \
		GOPROXY=file://${BAZEL_GOPROXY} \
		JAVA_HOME=${JAVA_HOME} \
		PYTHON_BIN_PATH=${PYTHON_CMD} \
		${LOCALBASE}/bin/bazel --batch --nohome_rc --nosystem_rc \
		--output_user_root=${WRKDIR}/bazel-root \
		build --repository_cache=${BAZEL_REPOSITORY_CACHE} \
		--jobs=${MAKE_JOBS_NUMBER} --compilation_mode=opt \
		--lockfile_mode=error --repository_disable_download \
		--force_pic \
		--features=system_include_paths --host_features=system_include_paths \
		--extra_toolchains=//bazel/freebsd:host_python_toolchain \
		--repo_env=PYTHON_BIN_PATH=${PYTHON_CMD} \
		--repo_env=JAVA_HOME=${JAVA_HOME} \
		--repo_env=YQ_BIN=${BAZEL_YQ_BIN} \
		--repo_env=GOPROXY=file://${BAZEL_GOPROXY} \
		--repo_env=DO_NOT_TRACK=1 \
		--java_runtime_version=local_jdk \
		--tool_java_runtime_version=local_jdk \
		--define=tcmalloc=disabled --define=hot_restart=disabled \
		--@proxy-wasm-cpp-host//bazel:engine=disabled \
		--cxxopt=-std=c++20 --host_cxxopt=-std=c++20 \
		--shell_executable=${LOCALBASE}/bin/bash \
		--action_env=PATH=${LOCALBASE}/bin:/bin:/usr/bin \
		--host_action_env=PATH=${LOCALBASE}/bin:/bin:/usr/bin \
		//source/exe:envoy-static

do-install:
	${INSTALL_PROGRAM} ${WRKSRC}/bazel-bin/source/exe/envoy-static \
		${STAGEDIR}${PREFIX}/bin/envoy
	@${MKDIR} ${STAGEDIR}${ETCDIR}
	${INSTALL_DATA} ${FILESDIR}/envoy.yaml.sample \
		${STAGEDIR}${ETCDIR}/envoy.yaml.sample

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${.CURDIR}/README.5BSD ${STAGEDIR}${DOCSDIR}

.include "${.CURDIR}/Makefile.bazeldeps"
.include <bsd.port.mk>
