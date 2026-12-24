PORTNAME=	cri-o
DISTVERSION=	1.37.0.g20260806
PORTREVISION=	54
CATEGORIES=	sysutils

MAINTAINER=	ports@FreeBSD.org
COMMENT=	Experimental FreeBSD Kubernetes CRI runtime using ocijail
WWW=		https://github.com/dfr/cri-o

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

RUN_DEPENDS=	conmon>=2.2.1_11:sysutils/conmon \
		ocijail>=0.6.1.20261016_4:sysutils/ocijail \
		containernetworking-plugins>=0.6_21:net/containernetworking-plugins \
		container-libs-common>=0:sysutils/containers-common
USES=		go:1.26,modules
USE_GITHUB=	yes
USE_RC_SUBR=	crio
GH_ACCOUNT=	dfr
# Tracking branch: freebsd-wip-1.37.0
GH_TAGNAME=	ae934645818a4fbdc23769d60a9cd5de0fe79c84
GO_TARGET=	./cmd/crio
GO_ENV+=	GOTOOLCHAIN=local
GO_LDFLAGS=	-X github.com/cri-o/cri-o/internal/version.buildCommit=${GH_TAGNAME}
GO_BUILDFLAGS+=	-tags=containers_image_openpgp,containers_image_ostree_stub
PLIST_FILES=	bin/crio \
		@sample\ etc/crio/crio.conf.sample

post-patch:
	${CP} ${FILESDIR}/ports_sample_test.go ${WRKSRC}/pkg/config/ports_sample_test.go
	${CP} ${FILESDIR}/ocicni_ifconfig_test.go ${WRKSRC}/vendor/github.com/cri-o/ocicni/pkg/ocicni/ocicni_ifconfig_test.go
	${CP} ${FILESDIR}/ocicni_cache_cancel_test.go ${WRKSRC}/vendor/github.com/cri-o/ocicni/pkg/ocicni/ocicni_cache_cancel_test.go
	${CP} ${FILESDIR}/ocicni_checknetwork_cancel_test.go ${WRKSRC}/vendor/github.com/cri-o/ocicni/pkg/ocicni/ocicni_checknetwork_cancel_test.go
	${CP} ${FILESDIR}/pod_lock_context_test.go ${WRKSRC}/vendor/github.com/cri-o/ocicni/pkg/ocicni/pod_lock_context_test.go
	${CP} ${FILESDIR}/loopback_cancel_freebsd_test.go ${WRKSRC}/vendor/github.com/cri-o/ocicni/pkg/ocicni/loopback_cancel_freebsd_test.go
	${CP} ${FILESDIR}/loopback_precancel_test.go ${WRKSRC}/vendor/github.com/cri-o/ocicni/pkg/ocicni/loopback_precancel_test.go
	${CP} ${FILESDIR}/resource_reinsert_test.go ${WRKSRC}/server/resource_reinsert_test.go
	${CP} ${FILESDIR}/resource_reinsert_export_test.go ${WRKSRC}/server/resource_reinsert_export_test.go
	${CP} ${FILESDIR}/container_shared_cpus_test.go ${WRKSRC}/server/container_shared_cpus_test.go
	${CP} ${FILESDIR}/container_image_env_test.go ${WRKSRC}/server/container_image_env_test.go
	${CP} ${FILESDIR}/container_image_env_export_test.go ${WRKSRC}/server/container_image_env_export_test.go
	${CP} ${FILESDIR}/container_image_env_create_test.go ${WRKSRC}/server/container_image_env_create_test.go
	${CP} ${FILESDIR}/sandbox_empty_status_freebsd_test.go ${WRKSRC}/server/sandbox_empty_status_freebsd_test.go

do-test-ocicni:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-run '^(TestIfconfigParsing|TestGetContainerDetailsIfconfig|TestGetContainerDetailsCanceled|TestGetContainerDetailsCancelInFlight|TestGetContainerDetailsCancelDuringMAC|TestCheckNetworkCacheMissCancelAfterIPv4|TestCheckNetworkCachedResultCanceled|TestPodLockCancellationAndReuse|TestCanceledPodLockDoesNotCreateEntry|TestPodLockCancelOneWaiterPreservesOtherWaiter|TestPodLockSeparatePodsRemainIndependent|TestLoopbackInitializationPreCanceled|TestLoopbackInitializationCancelInFlight|TestLoopbackInitializationPreCanceledAllPlatforms)$$' ./vendor/github.com/cri-o/ocicni/pkg/ocicni)

do-test-resource-store:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^TestServer$$' -count=1 ./server -ginkgo.focus='resource update container store identity')

do-test-env:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestAddImageAndCRIEnvMalformed|TestReapplySharedCPUsMalformedEnvironment)$$' -count=1 ./server)
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^TestServer$$' -count=1 ./server -ginkgo.focus='malformed image environment in create setup')

do-test-network-status:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestNetworkEmptyStatusIsErrorAndSetupCleansUp|TestGetSandboxIPsRejectsEmptyStatus|TestNetworkEmptyStatusTeardownFailureRemainsRetryable|TestGetSandboxIPsValidStatus|TestNetworkNilIPResultIsErrorAndCleansUp|TestGetSandboxIPsRejectsNilIPResult|TestCNIResultPrevalidationVersions|TestNetworkLegacyNilIPFailsBeforeConversionAndCleansUp|TestGetSandboxIPsForwardsCancellation)$$' -count=1 ./server)

do-test: do-test-ocicni do-test-resource-store do-test-env do-test-network-status
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off CRIO_PORTS_SAMPLE=${FILESDIR}/crio.conf.sample \
		${GO_CMD} test ${GO_TESTFLAGS} -tags=containers_image_openpgp,containers_image_ostree_stub \
		-run '^TestPortsSampleConfig$$' ./pkg/config)
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestRequestedPodOSRequiresMatchingHandler|TestRequiredImageSandboxReceiptRestartAndForgery)$$' ./server)
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^TestServer$$' -count=1 ./server -ginkgo.focus='Pod OS real CRI transport')

post-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/etc/crio
	${SED} -e 's|%%PREFIX%%|${PREFIX}|g' ${FILESDIR}/crio.conf.sample \
		> ${WRKDIR}/crio.conf.sample
	${INSTALL_DATA} ${WRKDIR}/crio.conf.sample \
		${STAGEDIR}${PREFIX}/etc/crio/crio.conf.sample

.include <bsd.port.mk>
