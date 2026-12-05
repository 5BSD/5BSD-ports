PORTNAME=	containernetworking-plugins
DISTVERSIONPREFIX=	freebsd-v
DISTVERSION=	0.6
PORTREVISION=	72
CATEGORIES=	net

MAINTAINER=	dfr@FreeBSD.org
COMMENT=	Networking plugins for container networking support
WWW=		https://www.cni.dev/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:no_targets
BUILD_DEPENDS=	bash:shells/bash

USE_GITHUB=	yes
GH_ACCOUNT=	dfr
GH_PROJECT=	plugins
GH_TUPLE=	golang:sys:v0.6.0:sys

pre-patch:
	${RM} -r ${WRKSRC}/vendor/golang.org/x/sys
	${LN} -s ${WRKDIR}/sys-* ${WRKSRC}/vendor/golang.org/x/sys

post-patch:
	${CP} ${FILESDIR}/explicit_gateway_conflict_test.go ${WRKSRC}/plugins/freebsd/main/bridge/explicit_gateway_conflict_test.go
	${CP} ${FILESDIR}/static_check_test.go ${WRKSRC}/plugins/ipam/static/static_check_test.go
	${CP} ${FILESDIR}/static_gateway_test.go ${WRKSRC}/plugins/ipam/static/static_gateway_test.go
	${CP} ${FILESDIR}/static_gateway_check_test.go ${WRKSRC}/plugins/ipam/static/static_gateway_check_test.go

do-build:
	cd ${WRKSRC} && ${SETENV} XDG_CACHE_HOME=${WRKDIR}/.cache GO=${GO_CMD} ./build_freebsd.sh

# The FreeBSD loopback tests exercise error paths without entering a jail.
do-test:
	cd ${WRKSRC} && ${SETENV} ${GO_ENV} GO111MODULE=on GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off \
		${GO_CMD} test -mod=vendor -count=1 -v \
		-run '^(TestAddStopsWhenJailAttachFails|TestAttachJailReportsLookupAndAttach|TestAddReturnsMissingLoopbackError|TestDeleteDoesNotAttachOrChangeNetwork|TestLoopbackRejectsMalformedPrevResultBeforeAttach|TestLoopbackPrevResultValidLegacy|TestLoopbackRejectsMalformedCurrentPrevResult|TestLoopbackPrevResultValidCurrent)$$' \
		./plugins/freebsd/main/loopback
	cd ${WRKSRC} && ${SETENV} ${GO_ENV} GO111MODULE=on GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off \
		${GO_CMD} test -mod=vendor -count=1 -v -run '^(TestExplicitGatewayAssignedConflict|TestImplicitGatewaySemantics|TestBridgeCheckMalformed|TestAddLegacyIPAMConversion|TestBridgeLookupDistinguishesEnumerationFailure|TestEnsureBridgeNeverCreatesOnLookupFailure|TestEnsureBridgeCreatesOnlyAfterConfirmedAbsence)$$' \
		./plugins/freebsd/main/bridge

	cd ${WRKSRC} && ${SETENV} ${GO_ENV} GO111MODULE=on GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off \
		${GO_CMD} test -mod=vendor -count=1 -run '^(TestCmdCheckConfiguredAddress|TestCmdCheckConfiguredAddressLegacy04|TestConfiguredAddressGatewayArg|TestGatewayArgKeepsRuntimeOverride|TestInvalidAddressStillRejected|TestGatewayArgKeepsArgsOverride|TestCmdCheckGatewayFromCNIArgs)$$' ./plugins/ipam/static

	cd ${WRKSRC} && ${SETENV} ${GO_ENV} GO111MODULE=on GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off \
		${GO_CMD} test -mod=vendor -count=1 -run '^(TestCheckReportsUnverifiedPFMappings|TestCheckRejectsMalformedPrevResult)$$' ./plugins/freebsd/meta/portmap

do-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/libexec/cni
	${MKDIR} ${STAGEDIR}${PREFIX}/etc/containers
	cd ${WRKSRC} && ${INSTALL_PROGRAM} bin/* ${STAGEDIR}${PREFIX}/libexec/cni
	${INSTALL_DATA} files/pf.conf.sample ${STAGEDIR}${PREFIX}/etc/containers

.include <bsd.port.mk>
