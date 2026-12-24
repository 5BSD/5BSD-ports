PORTNAME=	networking-5bsd
DISTVERSION=1.0.0
PORTREVISION=	1
CATEGORIES=	openstack python
PKGNAMEPREFIX=${PYTHON_PKGNAMEPREFIX}

MAINTAINER=ports@5bsd.org
COMMENT=Native 5BSD ML2 mechanism driver for OpenStack Neutron
WWW=https://docs.openstack.org/neutron/latest/

LICENSE=APACHE20
LICENSE_FILE=${WRKSRC}/LICENSE

BUILD_DEPENDS=${PYTHON_PKGNAMEPREFIX}pbr>=6.1.1:devel/py-pbr@${PY_FLAVOR} \
	${PYTHON_PKGNAMEPREFIX}openstack-setuptools>=80.9.0:openstack/py-openstack-setuptools@${PY_FLAVOR} \
	${PYTHON_PKGNAMEPREFIX}build>=1.2.2:devel/py-build@${PY_FLAVOR} \
	${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
RUN_DEPENDS=${PYTHON_PKGNAMEPREFIX}neutron>=29.0.0_2:openstack/py-neutron@${PY_FLAVOR} \
	${PYTHON_PKGNAMEPREFIX}neutron-lib>=5.0.0:openstack/py-neutron-lib@${PY_FLAVOR} \
	${PYTHON_PKGNAMEPREFIX}oslo.service>=4.8.0:devel/py-oslo.service@${PY_FLAVOR}

USES=python:3.11+
USE_PYTHON=autoplist pep517
NO_ARCH=yes
DISTFILES=
EXTRACT_ONLY=

WRKSRC=${WRKDIR}/${PORTNAME}-${DISTVERSION}
OPENSTACK_BUILD_SITE?=${LOCALBASE}/share/openstack-build/${PYTHON_VER}/lib/python${PYTHON_VER}/site-packages
MAKE_ENV+=PYTHONPATH=${OPENSTACK_BUILD_SITE}

do-extract:
	${MKDIR} ${WRKSRC}
	${CP} -R ${.CURDIR}/../networking-5bsd/. ${WRKSRC}/

post-stage:
	@${GREP} -qx '5bsd = networking_5bsd.mechanism:FiveBSDMechanismDriver' \
	    ${STAGEDIR}${PYTHONPREFIX_SITELIBDIR}/networking_5bsd-${DISTVERSION}.dist-info/entry_points.txt
	@${GREP} -qx 'neutron-5bsd-agent = networking_5bsd.service:main' \
	    ${STAGEDIR}${PYTHONPREFIX_SITELIBDIR}/networking_5bsd-${DISTVERSION}.dist-info/entry_points.txt

.include <bsd.port.mk>
