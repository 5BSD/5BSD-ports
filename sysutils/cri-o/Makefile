PORTNAME=	cri-o
DISTVERSION=	1.37.0.g20260806
PORTREVISION=	71
CATEGORIES=	sysutils

MAINTAINER=	ports@FreeBSD.org
COMMENT=	Experimental FreeBSD Kubernetes CRI runtime using ocijail
WWW=		https://github.com/dfr/cri-o

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

RUN_DEPENDS=	conmon>=2.2.1_11:sysutils/conmon \
		ocijail>=0.6.1.20261016_31:sysutils/ocijail \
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
	${CP} ${FILESDIR}/ocicni_pipe_test.go ${WRKSRC}/vendor/github.com/cri-o/ocicni/pkg/ocicni/ocicni_pipe_test.go
	${CP} ${FILESDIR}/platform_guards_linux.go ${WRKSRC}/server/platform_guards_linux.go
	${CP} ${FILESDIR}/platform_guards_linux_test.go ${WRKSRC}/server/platform_guards_linux_test.go
	${CP} ${FILESDIR}/address_portable_test.go ${WRKSRC}/server/address_portable_test.go
	${CP} ${FILESDIR}/address_validation_test.go ${WRKSRC}/server/address_validation_test.go
	${CP} ${FILESDIR}/legacy_result_test.go ${WRKSRC}/server/legacy_result_test.go
	${CP} ${FILESDIR}/nil_ip_test.go ${WRKSRC}/server/nil_ip_test.go
	${CP} ${FILESDIR}/empty_status_test.go ${WRKSRC}/server/empty_status_test.go
	${CP} ${FILESDIR}/pod_ip_selection_test.go ${WRKSRC}/server/pod_ip_selection_test.go
	${CP} ${FILESDIR}/ports_sample_test.go ${WRKSRC}/pkg/config/ports_sample_test.go
	${CP} ${FILESDIR}/ocicni_ifconfig_test.go ${WRKSRC}/vendor/github.com/cri-o/ocicni/pkg/ocicni/ocicni_ifconfig_test.go
	${CP} ${FILESDIR}/ocicni_cache_cancel_test.go ${WRKSRC}/vendor/github.com/cri-o/ocicni/pkg/ocicni/ocicni_cache_cancel_test.go
	${CP} ${FILESDIR}/ocicni_checknetwork_cancel_test.go ${WRKSRC}/vendor/github.com/cri-o/ocicni/pkg/ocicni/ocicni_checknetwork_cancel_test.go

# E5-0: the resource-domain handshake parser/probe and the Stopping accessor.
do-test-rdom-features:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(Test5BSDRDOMFeaturesParse|Test5BSDRDOMFeaturesAccessors|Test5BSDRDOMRuntimeProbe|TestContainerStoppingAccessor|Test5BSDRDOMCapsMatrix|Test5BSDRDOMCapsNested|TestRDOMCapsForPathProbesOnceAndDoesNotCacheFailure|TestRuntimeRDOMCapsUnknownOrEmptyHandler|TestRDOMSweepArgs)$$' ./internal/oci)

# E5-1: the CPU quota gate flip (per-bit gating) and the pins that stay strict.
do-test-resource-cpu:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestFreeBSDCPUBandwidthRule|TestFreeBSDCreateWithCapabilityKeepsTheOtherGates|TestFreeBSDUpdateWithCapability|TestFreeBSDPodQuotaStaysRejectedInE51|TestFreeBSDPodCPUBandwidthRule|TestFreeBSDPodCPUWithNestedQuota|TestFreeBSDPodUpdateValidationWithNestedQuota|TestPodSandboxCPUUsesTheRuntimeHandlersCapabilities|TestValidatePlatformResourceUpdate|TestFreeBSDPodCPUComposition|TestFreeBSDPodCPUGenerator)$$' ./server)

# E5-3: memory capability gating, live-resource parsing and readback target,
# persisted updates, the pod memory limit, the removed RCTL path, both CRI stats
# paths, and fail-closed OOM qualification from final ocijail evidence.
do-test-resource-memory:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(Test5BSDRDOMMemoryCapMatrix|TestParseRDOMResources|TestParseRDOMResourcesUnlimitedAndMalformed|TestApplyRDOMReadbackMapsUnlimitedMemoryToUnset|TestRDOMTargetUsesTheHandlersPathAndRoot|TestRDOMMemoryStatusNeverFallsBackOnAnUnknown|TestPersistOCIResourceConfigFields|TestPersistOCIResourceConfigLeavesAbsentFieldsAlone|TestPersistCPUQuotaWeightConfig|TestPlatformOOMRequiresMemoryEvidenceAndNoStop|TestPlatformOOMKilledMarkerAndEarlyReturn|Test5BSDRemovedRSSAnnotationRefused)$$' ./internal/oci)
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(Test5BSDMemoryCreateGate|Test5BSDMemoryUpdateGate|TestFreeBSDPodMemoryReachesThePodDomain|TestFreeBSDPodMemoryUpdateSection|Test5BSDMemoryResourcesPreserveStandardOCIAndClearLegacyRSS)$$' ./server)
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^TestServer$$' ./server -ginkgo.focus='FreeBSD pod memory updates')
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestFreeBSDResourceSpecPreservesHardMemoryForCapabilityPreflight)$$' ./internal/factory/container)
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestVerifyMemoryIsEnough)$$' ./internal/config/cgmgr)
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub,criostats_test \
		-run '^(TestRDOMMemoryUsageHasCommittedBytesAndFiniteHeadroom|TestRDOMMemoryUsageOmitsUnlimitedHeadroom|TestRDOMMemoryStatsOnBothCRIPaths)$$' ./internal/lib/statsserver)

# E5-1 review 1 M4: the OCI CPU section CRI-O writes for the kubelet's requests.
do-test-oci-json:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestFreeBSDResourceSpecRejectsUnenforcedFields|TestFreeBSDOCICPUSection)$$' ./internal/factory/container)

do-test: do-test-resource-cpu do-test-resource-memory do-test-oci-json

# E5-1 review 1 L1: go vet on both platforms and gofmt of what E5-1 and E5-3
# added.  Prints; the gate script keeps only diagnostics in those files.
do-vet-e51:
	-(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} vet -tags=test,containers_image_openpgp,containers_image_ostree_stub \
		./internal/oci ./server ./internal/factory/container 2>&1)
	-(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off GOOS=linux GOARCH=amd64 CGO_ENABLED=0 ${GO_CMD} vet \
		-tags=test,exclude_graphdriver_btrfs,exclude_graphdriver_devicemapper,containers_image_openpgp,containers_image_ostree_stub \
		./internal/oci ./server 2>&1)
	(cd ${GO_WRKSRC}; ${LOCALBASE}/bin/gofmt126 -l \
		internal/oci/rdom_caps.go internal/oci/rdom_caps_freebsd.go internal/oci/rdom_caps_other.go \
		internal/oci/rdom_caps_freebsd_test.go internal/oci/rdom_sweep_freebsd.go internal/oci/rdom_sweep_freebsd_test.go \
		server/rdom_caps.go server/rdom_sweep.go server/resource_cpu_freebsd.go server/resource_cpu_freebsd_test.go \
		server/resource_create_freebsd.go server/resource_update_freebsd.go server/resource_update_other.go \
		server/platform_guards_linux.go internal/factory/container/oci_cpu_json_test.go \
		internal/oci/oom_platform_freebsd.go internal/oci/oom_platform_freebsd_test.go internal/oci/oom_platform_other.go \
		internal/oci/rdom_target_freebsd.go internal/oci/resource_rdom_readback_freebsd.go \
		internal/oci/resource_rdom_readback_freebsd_test.go internal/oci/resource_memory_status_freebsd.go \
		internal/oci/resource_status_freebsd.go internal/oci/runtime_rss_freebsd.go internal/oci/runtime_rss_freebsd_test.go \
		internal/oci/resource_config_freebsd.go internal/oci/resource_config_resource_fields_freebsd_test.go \
		internal/lib/statsserver/rdom_memory_stats_freebsd.go internal/lib/statsserver/rdom_memory_stats_freebsd_test.go \
		internal/lib/statsserver/rdom_memory_paths_freebsd_test.go internal/factory/container/resource_spec_freebsd_test.go \
		server/resource_memory_gating_freebsd_test.go server/sandbox_memory_update_freebsd_test.go \
		server/sandbox_cpu_freebsd.go server/sandbox_resource_update_freebsd.go; echo GOFMT_DONE)

do-test-ocicni:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-run '^(TestIfconfigCancelClosesInheritedOutput|TestIfconfigExitedChildRetainsOutputIsError|TestIfconfigParsing|TestGetContainerDetailsIfconfig|TestGetContainerDetailsCanceled|TestGetContainerDetailsCancelInFlight|TestGetContainerDetailsCancelDuringMAC|TestCheckNetworkCacheMissCancelAfterIPv4|TestCheckNetworkCachedResultCanceled)$$' ./vendor/github.com/cri-o/ocicni/pkg/ocicni)

do-test: do-test-ocicni do-test-rdom-features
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

# Focused store identity regression; the other server specs are filtered.
do-test-resource-identity:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^TestServer$$' ./server -ginkgo.focus='resource update container store identity')

do-test: do-test-resource-identity

do-test-pod-ip-selection:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestSandboxIPSelectionRealCalls|TestSandboxIPsLegacyResult|TestSandboxIPsOnlyLoopback|TestSandboxStartOnlyLoopbackHasNoHostport)$$' ./server)

do-test: do-test-pod-ip-selection

do-test-empty-status:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestNetworkEmptyStatus|TestGetSandboxIPsRejectsEmptyStatus|TestGetSandboxIPsValidStatus)' ./server)

do-test: do-test-empty-status

do-test-nil-ip:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestNetworkNilIPResultIsErrorAndCleansUp|TestGetSandboxIPsRejectsNilIPResult|TestNetworkNilIPAfterValidDoesNotMapHostport)$$' ./server)

do-test: do-test-nil-ip

do-test-legacy-result:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestLegacy(MalformedNetworkResults|ValidConversion|MalformedCleanupCanRetry)|TestCNIConcreteResultVersions|TestCustomCNIResultHandling)$$' ./server)

do-test: do-test-legacy-result

do-test-address-validation:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestAddressValidationPortable|TestCNIAddressValidation|TestCNIAddressJSONFamilyConsistency|TestNetworkMissingAddressCleansUp|TestGetSandboxIPsRejectsMissingAddress|TestGetSandboxIPsMappedAddressUsesIPv4|TestNetworkMappedAddressUsesIPv4HostportFamily|TestNetworkMalformedLaterAddressHasNoHostportEffects)$$' ./server)

do-test: do-test-address-validation

# Optional cross-platform check. Running the resulting Linux binary requires
# Linux binary compatibility or a Linux host. See files/README.linux-tests.
do-test-linux-compile:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off GOOS=linux GOARCH=amd64 CGO_ENABLED=0 \
		${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,exclude_graphdriver_btrfs,exclude_graphdriver_devicemapper,containers_image_openpgp,containers_image_ostree_stub \
		-run '^(TestAddressValidationPortable|TestLinuxPlatformGuardsPreserveResourceInputs)$$' \
		-c -o ${WRKDIR}/crio-server-linux.test ./server)

do-test-linux-run: do-test-linux-compile
	${WRKDIR}/crio-server-linux.test -test.v \
		-test.run '^(TestAddressValidationPortable|TestLinuxPlatformGuardsPreserveResourceInputs)$$'

do-test-pod-resource-update:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} -count=1 \
		-tags=test,containers_image_openpgp,containers_image_ostree_stub \
		-run '^TestServer$$' ./server -ginkgo.focus='FreeBSD (pod CPU ancestor updates|recovered pod memory limits|pod memory updates)')

do-test: do-test-pod-resource-update

post-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/etc/crio
	${SED} -e 's|%%PREFIX%%|${PREFIX}|g' ${FILESDIR}/crio.conf.sample \
		> ${WRKDIR}/crio.conf.sample
	${INSTALL_DATA} ${WRKDIR}/crio.conf.sample \
		${STAGEDIR}${PREFIX}/etc/crio/crio.conf.sample

.include <bsd.port.mk>
