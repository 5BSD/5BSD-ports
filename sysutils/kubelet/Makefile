PORTNAME=	kubelet
DISTVERSION=	1.36.1.g20260724
PORTREVISION=	40
CATEGORIES=	sysutils

MAINTAINER=	ports@FreeBSD.org
COMMENT=	Experimental FreeBSD Kubernetes kubelet for 5BSD qualification
WWW=		https://github.com/dfr/kubernetes

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.26,modules
USE_GITHUB=	yes
USE_RC_SUBR=	kubelet
GH_ACCOUNT=	dfr
GH_PROJECT=	kubernetes
# Tracking branch: freebsd-kubelet-v1.36.1; updates must be qualified together.
GH_TAGNAME=	edf7be819240b65fd16808e216d17f89a3b849eb
GO_TARGET=	./cmd/kubelet
GO_ENV+=	GOTOOLCHAIN=local CGO_ENABLED=1
GO_LDFLAGS=	-X k8s.io/component-base/version.gitVersion=v1.36.1-5bsd.1 \
		-X k8s.io/component-base/version.gitCommit=${GH_TAGNAME} \
		-X k8s.io/component-base/version.gitMajor=1 \
		-X k8s.io/component-base/version.gitMinor=36
PLIST_FILES=	bin/kubelet \
		libexec/5bsd/kubelet-rdom-labels

# The boot and runtime feature check that the rc script runs on every kubelet
# start (E5-0): it reports, and advertises a resource label only for a control
# the runtime enforces on a kernel that has it.
post-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/libexec/5bsd
	${INSTALL_SCRIPT} ${FILESDIR}/kubelet-rdom-labels.sh \
		${STAGEDIR}${PREFIX}/libexec/5bsd/kubelet-rdom-labels
	${REINPLACE_CMD} -e 's|%%PREFIX%%|${PREFIX}|g' \
		${STAGEDIR}${PREFIX}/libexec/5bsd/kubelet-rdom-labels

# Ownership traversal uses portable os/syscall APIs. Keep the implementation
# and its regression tests in sync with the pinned upstream Linux version.
post-patch:
	${CP} ${WRKSRC}/pkg/volume/volume_linux.go ${WRKSRC}/pkg/volume/volume_freebsd.go
	${CP} ${WRKSRC}/pkg/volume/volume_linux_test.go ${WRKSRC}/pkg/volume/volume_freebsd_test.go
	${REINPLACE_CMD} -e 's|//go:build linux|//go:build freebsd|' \
		${WRKSRC}/pkg/volume/volume_freebsd.go \
		${WRKSRC}/pkg/volume/volume_freebsd_test.go

# Exercise the sandbox/CRI capability wiring as well as native RuntimeClasses.
do-test:
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} \
		-run '^(TestCreatePodSandboxRequestedOSBinding|TestRequestedPodOS|TestRequestedPodOSCapability|TestCreatePodSandbox_RuntimeClass|TestFreeBSDCPUIntentBeforeCreateAndResize|TestFreeBSDPodResizeRejectsQuantizedCPUIntent|TestFreeBSDMultiContainerResizePreflight|TestFreeBSDMinimumSharesStatusIsNotPositiveRequest|TestFreeBSDLegacyCPUResizePreflightBeforeCRI|TestFreeBSDDoPodResizePreflightBeforeAnyMutation|TestFreeBSDCPUResourceEnvelope|TestFreeBSDSandboxCPUInitialAndUpdate|TestFreeBSDSandboxDoesNotCapUnlimitedSibling|TestFreeBSDSandboxSidecarAndPodLevelResources|TestFreeBSDE51SharesAlwaysNeutralAndLimitIsQuota|TestFreeBSDE51SandboxCarriesNeutralCPU|TestFreeBSDE51SplitIntentChecks|TestFreeBSDE51NoResizeLoopForAnyQoSClass|TestFreeBSDE51CPURequestEventOncePerPod|TestFreeBSDE52PodCPUQuotaGateComesFromTheEnvironment|TestFreeBSDE52SandboxCarriesTheDeclaredAllQuota|TestFreeBSDE52GateOffKeepsTheInterimRule|TestFreeBSDE52PodLevelCPU|TestFreeBSDE52ResizeStaysRefusedWithTheGateOn|TestFreeBSDE53PodMemoryGateComesFromTheEnvironment|TestFreeBSDE53SandboxMemoryFollowsTheGate|TestFreeBSDE53PodLevelMemory)$$' \
		./pkg/kubelet/kuberuntime)
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} \
		-run '^(TestFreeBSDPodAggregateHeadroomOnlyWhenEveryPodIsLimited|TestSummaryProviderGetStatsNoSplitFileSystem|TestSummaryProviderGetStatsSplitImageFs|TestSummaryProviderGetCPUAndMemoryStats)$$' ./pkg/kubelet/server/stats)
	(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} test ${GO_TESTFLAGS} \
		-run '^TestFreeBSDResourcePolicies$$' ./pkg/kubelet/cm)

# E5-1 review 1 L1: go vet on both platforms and gofmt of what E5-1 added.
do-vet-e51:
	-(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off ${GO_CMD} vet ./pkg/kubelet/kuberuntime 2>&1)
	-(cd ${GO_WRKSRC}; ${SETENVI} ${WRK_ENV} ${MAKE_ENV} ${GO_ENV} \
		GOPROXY=off GOOS=linux GOARCH=amd64 CGO_ENABLED=0 ${GO_CMD} vet ./pkg/kubelet/kuberuntime 2>&1)
	(cd ${GO_WRKSRC}/pkg/kubelet/kuberuntime; ${LOCALBASE}/bin/gofmt126 -l \
		cpu_intent_freebsd_test.go kuberuntime_container_freebsd.go kuberuntime_cpu_freebsd.go \
		kuberuntime_cpu_freebsd_test.go kuberuntime_sandbox_freebsd.go kuberuntime_cpu_request_freebsd.go \
		cpu_quota_e51_freebsd_test.go kuberuntime_pod_memory_freebsd.go pod_memory_e53_freebsd_test.go; \
		cd ../server/stats && ${LOCALBASE}/bin/gofmt126 -l summary_sys_containers_freebsd.go \
		summary_available_freebsd_test.go; echo GOFMT_DONE)

.include <bsd.port.mk>
