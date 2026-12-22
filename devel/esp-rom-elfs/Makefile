PORTNAME=	esp-rom-elfs
DISTVERSION=	20260528
CATEGORIES=	devel
MASTER_SITES=	https://github.com/espressif/esp-rom-elfs/releases/download/${DISTVERSION}/

MAINTAINER=	ports@5bsd.org
COMMENT=	RISC-V ROM symbols for Espressif debugging
WWW=		https://github.com/espressif/esp-rom-elfs

BROKEN=		unfinished 5BSD port: see devel/esp-idf/STATUS.5BSD

LICENSE=	APACHE20

TEST_DEPENDS=	${LOCALBASE}/bin/riscv32-esp-elf-gdb:devel/riscv32-esp-elf-gdb

NO_BUILD=	yes
NO_ARCH=	yes
ESP_ROM_GDB?=	${LOCALBASE}/bin/riscv32-esp-elf-gdb

ROM_ELFS=	esp32c2_rev100_rom.elf esp32c2_rev200_rom.elf \
		esp32c3_rev0_rom.elf esp32c3_rev101_rom.elf esp32c3_rev3_rom.elf \
		esp32c5_rev0_rom.elf esp32c5_rev100_rom.elf esp32c61_rev100_rom.elf \
		esp32c6_rev0_rom.elf esp32h2_rev0_rom.elf \
		esp32p4_rev0_rom.elf esp32p4_rev300_rom.elf esp32s31_rev0_rom.elf

do-install:
	${MKDIR} ${STAGEDIR}${DATADIR}
.for elf in ${ROM_ELFS}
	${INSTALL_DATA} ${WRKDIR}/${elf} ${STAGEDIR}${DATADIR}/${elf}
	@${ECHO_CMD} ${DATADIR_REL}/${elf} >> ${TMPPLIST}
.endfor

do-test:
.for elf in ${ROM_ELFS}
	@${READELF} -h ${STAGEDIR}${DATADIR}/${elf} | ${GREP} -q 'RISC-V'
.endfor
	@${SETENV} PYTHONDONTWRITEBYTECODE=1 ${ESP_ROM_GDB} -nx -batch \
	    -ex 'file ${STAGEDIR}${DATADIR}/esp32c3_rev0_rom.elf' \
	    -ex 'info address ets_printf' > ${WRKDIR}/rom-symbol-test.log
	@${GREP} -q 'Symbol "ets_printf" is at' ${WRKDIR}/rom-symbol-test.log

.include <bsd.port.mk>
