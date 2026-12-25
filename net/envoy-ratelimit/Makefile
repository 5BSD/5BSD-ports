PORTNAME=	envoy-ratelimit
DISTVERSION=	1.4.1.20261121
PORTREVISION=	1
CATEGORIES=	net

MAINTAINER=	kory@5bsd.org
COMMENT=	Global rate-limit service for Envoy Proxy
WWW=		https://github.com/envoyproxy/ratelimit

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

USES=		go:1.27,modules
# Match Envoy Gateway 1.10.1's DefaultRateLimitImage source revision.
GO_MODULE=	github.com/envoyproxy/ratelimit@v1.4.1-0.20261121160830-a7a61514108a
GO_TARGET=	./src/service_cmd:envoy-ratelimit \
		./src/config_check_cmd:envoy-ratelimit-config-check

PLIST_FILES=	bin/envoy-ratelimit bin/envoy-ratelimit-config-check
PORTDOCS=	README.5BSD
OPTIONS_DEFINE=	DOCS

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${.CURDIR}/README.5BSD ${STAGEDIR}${DOCSDIR}

.include <bsd.port.mk>
