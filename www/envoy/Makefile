PORTNAME=	envoy
DISTVERSION=	1.40.2
DISTVERSIONPREFIX=	v
CATEGORIES=	www

# Git revision recorded in the release archive's pax comment. Envoy also
# uses this hexadecimal revision for the ELF build ID.
ENVOY_SOURCE_REVISION=	b2d89e0ae53916f28770771fbdd49c5c99c5c5a2

MAINTAINER=	danfe@FreeBSD.org
COMMENT=	Edge and service proxy for cloud-native applications
WWW=		https://www.envoyproxy.io/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

ONLY_FOR_ARCHS=	amd64
ONLY_FOR_ARCHS_REASON=	the pinned cargo-bazel build helper is Linux x86-64

# post-fetch runs Bazel's module extensions as well as downloading archives.
FETCH_DEPENDS=	bazel9>=9.3.1:devel/bazel9 \
		go-yq>=4.54.3:textproc/go-yq \
		${PYTHON_CMD}:${PYTHON_PORTSDIR} \
		${LINUXBASE}/lib64/ld-linux-x86-64.so.2:emulators/linux_base-rl9
BUILD_DEPENDS=	${FETCH_DEPENDS}

BAZEL_YQ_BIN?=	${LOCALBASE}/bin/yq
CARGO_BAZEL_GENERATOR_URL?=	https://github.com/bazelbuild/rules_rust/releases/download/0.74.0/cargo-bazel-x86_64-unknown-linux-gnu
CARGO_BAZEL_GENERATOR_SHA256?=	352c66d53625f9193fee633ab98d92df73cb7ed820ebef839c84fb09a4213770

USES=		compiler:c++20-lang cpe python:build
CPE_VENDOR=	${PORTNAME}proxy
USE_GITHUB=	yes
GH_ACCOUNT=	envoyproxy
USE_RC_SUBR=	envoy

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

post-extract:
	@${ECHO_CMD} ${ENVOY_SOURCE_REVISION} > ${WRKSRC}/SOURCE_VERSION

# Fetch Bazel's locked, integrity-checked dependencies during the ports fetch
# phase. Keeping the repository cache in DISTDIR lets the later build run with
# repository downloads disabled.
post-fetch:
	@${MKDIR} ${WRKDIR}/bazel-prefetch ${WRKDIR}/bazel-home \
		${WRKDIR}/bazel-fetch-root
	${TAR} -xf ${DISTDIR}/${DISTNAME}${EXTRACT_SUFX} \
		-C ${WRKDIR}/bazel-prefetch
	cd ${WRKDIR}/bazel-prefetch/envoy-${DISTVERSION} && \
		for p in ${FILESDIR}/patch-*; do \
			${PATCH} ${PATCH_ARGS} < $$p || exit 1; \
		done
	cd ${WRKDIR}/bazel-prefetch/envoy-${DISTVERSION} && \
		${SETENV} HOME=${WRKDIR}/bazel-home \
		JAVA_HOME=${LOCALBASE}/openjdk21 \
		PYTHON_BIN_PATH=${PYTHON_CMD} \
		${LOCALBASE}/bin/bazel --batch --nohome_rc --nosystem_rc \
		--output_user_root=${WRKDIR}/bazel-fetch-root \
		fetch --repository_cache=${DISTDIR}/bazel-repository-cache \
		--jobs=${MAKE_JOBS_NUMBER} --lockfile_mode=error \
		--force_pic \
		--features=system_include_paths --host_features=system_include_paths \
		--extra_toolchains=//bazel/freebsd:host_python_toolchain \
		--repo_env=PYTHON_BIN_PATH=${PYTHON_CMD} \
		--repo_env=JAVA_HOME=${LOCALBASE}/openjdk21 \
		--repo_env=YQ_BIN=${BAZEL_YQ_BIN} \
		--repo_env=CARGO_BAZEL_GENERATOR_URL=${CARGO_BAZEL_GENERATOR_URL} \
		--repo_env=CARGO_BAZEL_GENERATOR_SHA256=${CARGO_BAZEL_GENERATOR_SHA256} \
		--java_runtime_version=local_jdk \
		--tool_java_runtime_version=local_jdk \
		--define=tcmalloc=disabled --define=hot_restart=disabled \
		--@proxy-wasm-cpp-host//bazel:engine=disabled \
		--cxxopt=-std=c++20 --host_cxxopt=-std=c++20 \
		--shell_executable=${LOCALBASE}/bin/bash \
		--action_env=PATH=${LOCALBASE}/bin:/bin:/usr/bin \
		--host_action_env=PATH=${LOCALBASE}/bin:/bin:/usr/bin \
		//source/exe:envoy-static

do-build:
	@${MKDIR} ${WRKDIR}/bazel-home ${WRKDIR}/bazel-root
	cd ${WRKSRC} && ${SETENV} HOME=${WRKDIR}/bazel-home \
		JAVA_HOME=${LOCALBASE}/openjdk21 \
		PYTHON_BIN_PATH=${PYTHON_CMD} \
		${LOCALBASE}/bin/bazel --batch --nohome_rc --nosystem_rc \
		--output_user_root=${WRKDIR}/bazel-root \
		build --repository_cache=${DISTDIR}/bazel-repository-cache \
		--jobs=${MAKE_JOBS_NUMBER} --compilation_mode=opt \
		--lockfile_mode=error --repository_disable_download \
		--force_pic \
		--features=system_include_paths --host_features=system_include_paths \
		--extra_toolchains=//bazel/freebsd:host_python_toolchain \
		--repo_env=PYTHON_BIN_PATH=${PYTHON_CMD} \
		--repo_env=JAVA_HOME=${LOCALBASE}/openjdk21 \
		--repo_env=YQ_BIN=${BAZEL_YQ_BIN} \
		--repo_env=CARGO_BAZEL_GENERATOR_URL=${CARGO_BAZEL_GENERATOR_URL} \
		--repo_env=CARGO_BAZEL_GENERATOR_SHA256=${CARGO_BAZEL_GENERATOR_SHA256} \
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

.include <bsd.port.mk>
