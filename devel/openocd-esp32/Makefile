PORTNAME=	openocd-esp32
DISTVERSION=	0.12.0.20260831
CATEGORIES=	devel

MAINTAINER=	ports@5bsd.org
COMMENT=	Espressif OpenOCD with native USB JTAG support
WWW=		https://github.com/espressif/openocd-esp32

BROKEN=		unfinished 5BSD port: see devel/esp-idf/STATUS.5BSD

LICENSE=	GPLv2
LICENSE_FILE=	${WRKSRC}/COPYING

LIB_DEPENDS=	libcapstone.so:devel/capstone

USES=		autoreconf gmake libtool makeinfo pkgconfig
USE_GITHUB=	yes
GH_ACCOUNT=	espressif
GH_TAGNAME=	v0.12.0-esp32-20260831
GH_TUPLE=	msteveb:jimtcl:f160866171457474f7c4d6ccda70f9b77524407e:jimtcl/jimtcl

GNU_CONFIGURE=	yes
GNU_CONFIGURE_PREFIX=	${PREFIX}/esp-openocd
GNU_CONFIGURE_MANPREFIX=	${GNU_CONFIGURE_PREFIX}/share
CONFIGURE_ARGS=	--with-capstone --enable-internal-jimtcl --enable-esp-usb-jtag \
		--disable-internal-libjaylink --disable-jlink --disable-werror
CONFIGURE_ENV+=	libusb_CFLAGS=" " libusb_LIBS="-lusb"
CFLAGS+=	-Wno-error=strict-prototypes -Wno-error=unused-but-set-variable

post-patch:
	${INSTALL_SCRIPT} ${FILESDIR}/guess-rev.sh ${WRKSRC}/guess-rev.sh

do-test:
	@${STAGEDIR}${PREFIX}/esp-openocd/bin/openocd --version > ${WRKDIR}/version.log 2>&1
	@${GREP} 'Open On-Chip Debugger v0.12.0-esp32-20260831 ' ${WRKDIR}/version.log
	${STAGEDIR}${PREFIX}/esp-openocd/bin/openocd \
	    -s ${STAGEDIR}${PREFIX}/esp-openocd/share/openocd/scripts \
	    -f interface/esp_usb_jtag.cfg \
	    -c 'if {[adapter name] ne "esp_usb_jtag"} {error "wrong adapter"}' -c exit
.for chip in c2 c3 c5 c6 c61 h2 h21 h4 p4 s31
	@${STAGEDIR}${PREFIX}/esp-openocd/bin/openocd \
	    -s ${STAGEDIR}${PREFIX}/esp-openocd/share/openocd/scripts \
	    -f interface/esp_usb_jtag.cfg -f target/esp32${chip}.cfg \
	    -c 'if {[llength [target names]] == 0} {error "no target configured"}' -c exit \
	    > ${WRKDIR}/target-${chip}.log 2>&1 || \
	    { ${CAT} ${WRKDIR}/target-${chip}.log; exit 1; }
	@if ${GREP} -q "doesn't match the .cfg file version" ${WRKDIR}/target-${chip}.log; then \
	    ${CAT} ${WRKDIR}/target-${chip}.log; exit 1; fi
.endfor

post-install:
	@${FIND} -s ${STAGEDIR}${PREFIX}/esp-openocd \( -type f -o -type l \) | \
	    ${SED} 's,^${STAGEDIR}${PREFIX}/,,' >> ${TMPPLIST}

.include <bsd.port.mk>
