PORTNAME=	pico-sdk-suite
DISTVERSION=	2.3.1
PORTREVISION=	3
CATEGORIES=	devel

MAINTAINER=	kory@5bsd.org
COMMENT=	Raspberry Pi Pico SDK with native host tools
WWW=		https://github.com/raspberrypi/pico-sdk

LICENSE=	BSD3CLAUSE

.if !defined(PICO_SDK_DEVELOPMENT)
IGNORE=		port under development: target toolchains and package tests are incomplete; see devel/esp-idf/STATUS.5BSD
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
PICO_SDK_PATH?=	${PICO_TEST_PREFIX}/share/pico-sdk
PICO_PICOTOOL?=	${PICO_TEST_PREFIX}/bin/picotool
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


	${SETENV} PICO_SDK_PATH=${PICO_SDK_PATH} PICO_TOOLCHAIN_PATH=${PICO_ARM_CC:H} \
	    PATH=${PICO_TEST_PREFIX}/bin:${PATH} ${PICO_CMAKE} \
	    -S ${FILESDIR}/firmware-probe -B ${WRKDIR}/firmware-arm -G Ninja \
	    -DCMAKE_MAKE_PROGRAM=${PICO_NINJA} -DCMAKE_PREFIX_PATH=${PICO_TEST_PREFIX} \
	    -DPICO_BOARD=pico2 -DPICO_PLATFORM=rp2350-arm-s -DFETCHCONTENT_FULLY_DISCONNECTED=ON
	${PICO_CMAKE} --build ${WRKDIR}/firmware-arm --parallel ${MAKE_JOBS_NUMBER}
	/usr/bin/readelf -h ${WRKDIR}/firmware-arm/pico_suite_firmware_probe.elf > ${WRKDIR}/firmware-arm-header.txt
	${GREP} -Eq 'Class:[[:space:]]+ELF32' ${WRKDIR}/firmware-arm-header.txt
	${GREP} -Eq 'Machine:[[:space:]]+ARM' ${WRKDIR}/firmware-arm-header.txt
	${PICO_PICOTOOL} info ${WRKDIR}/firmware-arm/pico_suite_firmware_probe.uf2 > ${WRKDIR}/firmware-arm-info.txt
	${GREP} -q 'rp2350-arm-s' ${WRKDIR}/firmware-arm-info.txt
	${SETENV} PICO_SDK_PATH=${PICO_SDK_PATH} PICO_TOOLCHAIN_PATH=${PICO_RISCV_CC:H} \
	    PATH=${PICO_TEST_PREFIX}/bin:${PATH} ${PICO_CMAKE} \
	    -S ${FILESDIR}/firmware-probe -B ${WRKDIR}/firmware-riscv -G Ninja \
	    -DCMAKE_MAKE_PROGRAM=${PICO_NINJA} -DCMAKE_PREFIX_PATH=${PICO_TEST_PREFIX} \
	    -DPICO_BOARD=pico2 -DPICO_PLATFORM=rp2350-riscv -DFETCHCONTENT_FULLY_DISCONNECTED=ON
	${PICO_CMAKE} --build ${WRKDIR}/firmware-riscv --parallel ${MAKE_JOBS_NUMBER}
	/usr/bin/readelf -h ${WRKDIR}/firmware-riscv/pico_suite_firmware_probe.elf > ${WRKDIR}/firmware-riscv-header.txt
	${GREP} -Eq 'Class:[[:space:]]+ELF32' ${WRKDIR}/firmware-riscv-header.txt
	${GREP} -Eq 'Machine:[[:space:]]+RISC-V' ${WRKDIR}/firmware-riscv-header.txt
	${PICO_PICOTOOL} info ${WRKDIR}/firmware-riscv/pico_suite_firmware_probe.uf2 > ${WRKDIR}/firmware-riscv-info.txt
	${GREP} -q 'rp2350-riscv' ${WRKDIR}/firmware-riscv-info.txt

.include <bsd.port.mk>
