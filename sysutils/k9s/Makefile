PORTNAME=	k9s
DISTVERSIONPREFIX=	v
DISTVERSION=	0.51.0
PORTREVISION=	9
CATEGORIES=	sysutils

MAINTAINER=	gogolok@gmail.com
COMMENT=	Kubernetes command-line tool
WWW=		https://github.com/derailed/k9s

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

ONLY_FOR_ARCHS=	aarch64 amd64
ONLY_FOR_ARCHS_REASON=	module modernc.org/sqlite only supported on aarch64 and amd64

RUN_DEPENDS=	kubectl>=0:sysutils/kubectl

USES=		go:modules
GO_MODULE=	github.com/derailed/k9s
GO_BUILDFLAGS=	-ldflags="-X github.com/derailed/k9s/cmd.version=${DISTVERSIONFULL} \
		-X github.com/derailed/k9s/cmd.date=$$(date -u +'%Y-%m-%dT%H:%M:%SZ') \
		-X github.com/derailed/k9s/cmd.commit=558caafe7ba067467de46b320cc22ef11fef9c34"

PLIST_FILES=	bin/${PORTNAME}

# Bounded upstream coverage for port parsing, client context, and display model.
GO_TESTTARGET= ./internal/port ./internal/client ./internal/model1
GO_TESTFLAGS+= -count=1

.include <bsd.port.mk>
