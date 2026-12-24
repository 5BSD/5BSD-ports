PORTNAME=	riscv32-esp-elf
COMMENT=	Espressif ESP32 toolchain for RISC-V-based MCUs
FLAVORS=	idf61
MASTERDIR=	${.CURDIR}/../esp-toolchain-master

do-test:
	@${PRINTF} 'int main(void) { return 42; }\n' > ${WRKDIR}/compiler-smoke.c
	${STAGEDIR}${PREFIX}/${XTENSA_ROOT_DIR}/bin/riscv32-esp-elf-gcc \
	    -march=rv32imac_zicsr_zifencei -mabi=ilp32 -nostdlib \
	    -Wl,-e,main -o ${WRKDIR}/compiler-smoke.elf ${WRKDIR}/compiler-smoke.c
	@${READELF} -h ${WRKDIR}/compiler-smoke.elf | ${GREP} -q 'RISC-V'
	@${PRINTF} '#include <cstdint>\nextern "C" int main() { std::uint32_t x = 42; return x; }\n' > ${WRKDIR}/compiler-smoke.cc
	${STAGEDIR}${PREFIX}/${XTENSA_ROOT_DIR}/bin/riscv32-esp-elf-g++ \
	    -march=rv32imac_zicsr_zifencei -mabi=ilp32 -nostdlib \
	    -Wl,-e,main -o ${WRKDIR}/compiler-smoke-cxx.elf ${WRKDIR}/compiler-smoke.cc
	@${READELF} -h ${WRKDIR}/compiler-smoke-cxx.elf | ${GREP} -q 'RISC-V'

.include "${MASTERDIR}/Makefile"
