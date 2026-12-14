PORTNAME=	pico-sdk-suite
DISTVERSION=	2.3.1
CATEGORIES=	devel

MAINTAINER=	kory@5bsd.org
COMMENT=	Raspberry Pi Pico SDK with native host tools
WWW=		https://github.com/raspberrypi/pico-sdk

LICENSE=	BSD3CLAUSE

.if !defined(PICO_SDK_DEVELOPMENT)
IGNORE=		port under development: target toolchains and package tests are incomplete
.endif

RUN_DEPENDS=	cmake:devel/cmake-core \
		ninja:devel/ninja \
		pico-sdk>=2.3.1<2.4:devel/pico-sdk \
		pioasm>=2.3.1<2.4:devel/pioasm \
		picotool>=2.3.1<2.4:devel/picotool

USES=		metaport
PICO_CMAKE?=	${LOCALBASE}/bin/cmake
PICO_NINJA?=	${LOCALBASE}/bin/ninja
PICO_TEST_PREFIX?=	${LOCALBASE}

do-test:
	${PICO_CMAKE} -S ${FILESDIR}/tools-probe -B ${WRKDIR}/tools-probe \
	    -G Ninja -DCMAKE_MAKE_PROGRAM=${PICO_NINJA} \
	    -DCMAKE_PREFIX_PATH="${PICO_TEST_PREFIX}" \
	    -DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF
	${PICO_CMAKE} --build ${WRKDIR}/tools-probe

.include <bsd.port.mk>
