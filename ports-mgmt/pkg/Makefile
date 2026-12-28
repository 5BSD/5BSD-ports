PORTNAME=	pkg
DISTVERSION=	2.9.4
PORTREVISION=	1
# 5BSD: the epoch makes this pkg compare newer than any FreeBSD pkg.  pkg's
# self-upgrade check (new_pkg_version) takes the highest version in any
# enabled repository, ignoring priority: without the epoch a newer
# FreeBSD-ports pkg replaces this one and silently drops 5BSD's libpkg fixes
# (files/).  This pkg uses FreeBSD's database schema (42); it converts a
# database left at 5BSD's former schema 1000 back once (pkgdb_downgrade_5bsd
# in files/patch-libpkg_pkgdb.c).  Never remove the epoch, and if FreeBSD
# ever sets a PORTEPOCH on ports-mgmt/pkg, raise ours above it.
PORTEPOCH=	1
_PKG_VERSION=	${DISTVERSION}
CATEGORIES=	ports-mgmt

MAINTAINER=	pkg@FreeBSD.org
COMMENT=	Package manager
WWW=		https://github.com/freebsd/pkg

LICENSE=	BSD2CLAUSE

USE_GITHUB=	yes
GH_ACCOUNT=	freebsd

USE_LDCONFIG=	${PREFIX}/lib/compat/pkg
USE_RC_SUBR=	pkg_triggers
HAS_CONFIGURE=	yes
PORTDOCS=	NEWS
PORTSCOUT=	ignore:1
CONFIGURE_ARGS=	--prefix="${PREFIX}" \
		--mandir="${PREFIX}/share/man"
CONFIGURE_ENV=	CC_FOR_BUILD="${CC}"

# Use a submake as 'deinstall install' needs to reevaluate PKG_REGISTER
# so that pkg-static is used from the wrkdir
USE_SUBMAKE=	yes

OPTIONS_DEFINE=	DOCS

.if !exists(/usr/include/jail.h)
EXTRA_PATCHES=	${FILESDIR}/extra-patch-docs_pkg.8
.endif

.include <bsd.port.pre.mk>

# 5BSD: no patch may change pkg's database format, its migrations or the
# bundled SQLite build, so FreeBSD's pkg can always read the database
# (files/check-schema-aligned.sh, 5bsd-designs/pkg-schema-realign.md).
pre-patch:
	@${SH} ${FILESDIR}/check-schema-aligned.sh ${FILESDIR}/patch-* ${EXTRA_PATCHES}

.if defined(WITH_DEBUG)
MAKE_ARGS+=	DEBUG_FLAGS="${DEBUG_FLAGS}"
.endif

.if defined(WITH_PKG)
.if ${WITH_PKG} == devel
IGNORE=	WITH_PKG is defined to 'devel', this version is the stable one
.endif
.endif

#define PKG_DEPENDS to nothing to avoid infinite loop looking for pkg :)
PKG_DEPENDS=
.undef INSTALLS_DEPENDS

# Use the internal pkg instead, generally, unless this is a cross-build,
# in which case that won't work. Hope for the best then.
.if !defined(CROSS_TOOLCHAIN)
PKG_BIN=	${WRKSRC}/src/pkg-static
.endif

post-install:
	${INSTALL_DATA} ${WRKSRC}/src/pkg.conf.sample ${STAGEDIR}${PREFIX}/etc/
	@${MKDIR} ${STAGEDIR}${PREFIX}/lib/compat/pkg

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${WRKSRC}/NEWS ${STAGEDIR}${DOCSDIR}/NEWS

.include <bsd.port.post.mk>
