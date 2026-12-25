PORTNAME=	ovs
PORTVERSION=	3.7.2
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	akoshibe@gmail.com
COMMENT=	Python Open vSwitch library
WWW=		https://github.com/openvswitch/ovs/tree/master/python

LICENSE=	APACHE20

BUILD_DEPENDS=	${PY_SETUPTOOLS} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}sortedcontainers>=0:devel/py-sortedcontainers@${PY_FLAVOR}

USES=		cpe python
USE_PYTHON=	autoplist pep517
CPE_PRODUCT=	openvswitch
NO_ARCH=	yes

# The optional ovs._json speedup links libopenvswitch and is skipped by
# setup.py whenever it fails to build, so whether it is present would depend
# on the build host.  Build the pure-Python library every time.
post-patch:
	@${REINPLACE_CMD} -e '/ext_modules=\[setuptools.Extension/,/extra_link_args=extra_libs)\],/d' \
		${WRKSRC}/setup.py

.include <bsd.port.mk>
