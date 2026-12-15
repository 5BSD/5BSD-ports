PORTNAME=	pico-sdk-suite
DISTVERSION=	2.3.1
PORTREVISION=	3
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
		${LOCALBASE}/gcc-arm-embedded-14.2.rel1/bin/arm-none-eabi-gcc:devel/gcc-arm-embedded \
		${LOCALBASE}/riscv32-pico-elf/bin/riscv32-pico-elf-gcc:devel/riscv32-pico-elf \
		pico-sdk>=2.3.1<2.4:devel/pico-sdk \
		pioasm>=2.3.1<2.4:devel/pioasm \
		picotool>=2.3.1<2.4:devel/picotool

USES=		metaport python:3.10+,build
PICO_CMAKE?=	${LOCALBASE}/bin/cmake
PICO_NINJA?=	${LOCALBASE}/bin/ninja
PICO_TEST_PREFIX?=	${LOCALBASE}
PICO_ARM_CC?=	${LOCALBASE}/gcc-arm-embedded-14.2.rel1/bin/arm-none-eabi-gcc
PICO_ARM_CXX?=	${LOCALBASE}/gcc-arm-embedded-14.2.rel1/bin/arm-none-eabi-g++
PICO_RISCV_CC?=	${LOCALBASE}/riscv32-pico-elf/bin/riscv32-pico-elf-gcc
PICO_RISCV_CXX?=	${LOCALBASE}/riscv32-pico-elf/bin/riscv32-pico-elf-g++

# A bypassed dependency build must not create an incomplete metapackage.
pre-package:
	${PYTHON_CMD} ${FILESDIR}/check-package-deps.py ${PKG_BIN} ${RUN_DEPENDS:C/.*/"&"/}

do-test:
	${SETENV} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} ${FILESDIR}/check-package-deps-test.py ${FILESDIR}/check-package-deps.py
	${PICO_CMAKE} -S ${FILESDIR}/tools-probe -B ${WRKDIR}/tools-probe \
	    -G Ninja -DCMAKE_MAKE_PROGRAM=${PICO_NINJA} \
	    -DCMAKE_PREFIX_PATH="${PICO_TEST_PREFIX}" \
	    -DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF
	${PICO_CMAKE} --build ${WRKDIR}/tools-probe --parallel ${MAKE_JOBS_NUMBER}
	${PICO_RISCV_CC} -march=rv32imac_zicsr_zifencei_zba_zbb_zbs_zbkb \
	    -mabi=ilp32 -mstrict-align -mtune=hazard3 -c \
	    ${FILESDIR}/tools-probe/compiler.c -o ${WRKDIR}/tools-probe/compiler.o
	/usr/bin/readelf -h ${WRKDIR}/tools-probe/compiler.o > ${WRKDIR}/tools-probe/compiler-header.txt
	${GREP} -Eq 'Class:[[:space:]]+ELF32' ${WRKDIR}/tools-probe/compiler-header.txt
	${GREP} -Eq 'Machine:[[:space:]]+RISC-V' ${WRKDIR}/tools-probe/compiler-header.txt
	${PICO_ARM_CC} -mcpu=cortex-m33 -mthumb -c \
	    ${FILESDIR}/tools-probe/compiler.c -o ${WRKDIR}/tools-probe/compiler-arm.o
	/usr/bin/readelf -h ${WRKDIR}/tools-probe/compiler-arm.o > ${WRKDIR}/tools-probe/compiler-arm-header.txt
	${GREP} -Eq 'Class:[[:space:]]+ELF32' ${WRKDIR}/tools-probe/compiler-arm-header.txt
	${GREP} -Eq 'Machine:[[:space:]]+ARM' ${WRKDIR}/tools-probe/compiler-arm-header.txt
	${PICO_ARM_CXX} -mcpu=cortex-m33 -mthumb -specs=nosys.specs \
	    ${FILESDIR}/tools-probe/compiler.cc -o ${WRKDIR}/tools-probe/compiler-arm-cxx.elf
	/usr/bin/readelf -h ${WRKDIR}/tools-probe/compiler-arm-cxx.elf > ${WRKDIR}/tools-probe/compiler-arm-cxx-header.txt
	${GREP} -Eq 'Class:[[:space:]]+ELF32' ${WRKDIR}/tools-probe/compiler-arm-cxx-header.txt
	${GREP} -Eq 'Machine:[[:space:]]+ARM' ${WRKDIR}/tools-probe/compiler-arm-cxx-header.txt
	${PICO_RISCV_CXX} -march=rv32imac_zicsr_zifencei_zba_zbb_zbs_zbkb \
	    -mabi=ilp32 -mstrict-align -mtune=hazard3 -specs=nosys.specs \
	    ${FILESDIR}/tools-probe/compiler.cc -o ${WRKDIR}/tools-probe/compiler-riscv-cxx.elf
	/usr/bin/readelf -h ${WRKDIR}/tools-probe/compiler-riscv-cxx.elf > ${WRKDIR}/tools-probe/compiler-riscv-cxx-header.txt
	${GREP} -Eq 'Class:[[:space:]]+ELF32' ${WRKDIR}/tools-probe/compiler-riscv-cxx-header.txt
	${GREP} -Eq 'Machine:[[:space:]]+RISC-V' ${WRKDIR}/tools-probe/compiler-riscv-cxx-header.txt

.include <bsd.port.mk>
