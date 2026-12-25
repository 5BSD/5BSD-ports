PORTNAME=	os-ken
DISTVERSION=	4.2.2
PORTREVISION=	1
CATEGORIES=	openstack python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
DISTNAME=	os_ken-${DISTVERSION}

MAINTAINER=	ports@5bsd.org
COMMENT=	Software defined networking framework for OpenStack
WWW=		https://docs.openstack.org/os-ken/latest/


# The VRRP service and the Zebra client assume Linux, and the OVSDB server
# (services/protocols/ovsdb) does not know the state machine of ovs 3.x.
# Neutron uses the packet and OpenFlow libraries only.

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=6.1.1:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}openstack-setuptools>=80.9.0:openstack/py-openstack-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=2.0.0:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}eventlet>=0.27.0:net/py-eventlet@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}msgpack>=1.0.0:devel/py-msgpack@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}ncclient>=0.6.13:net-mgmt/py-ncclient@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}netaddr>=0.7.18:net/py-netaddr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.config>=5.1.0:devel/py-oslo.config@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}ovs>=3.7.2:devel/py-ovs@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}packaging>=20.4:devel/py-packaging@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}routes>=2.3.1:www/py-routes@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}webob>=1.8.2:www/py-webob@${PY_FLAVOR}

USES=		python:3.10+
USE_PYTHON=	autoplist concurrent pep517
NO_ARCH=	yes

OPENSTACK_BUILD_SITE?=	${LOCALBASE}/share/openstack-build/${PYTHON_VER}/lib/python${PYTHON_VER}/site-packages
MAKE_ENV+=	PYTHONPATH=${OPENSTACK_BUILD_SITE}

do-test:
	@cd ${WRKDIR} && ${SETENV} HOME=${WRKDIR} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} \
		${PYTHON_CMD} -m unittest os_ken.tests.unit.lib.test_vsctl

.include <bsd.port.mk>
