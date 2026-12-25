PORTNAME=	openstack-placement
DISTVERSION=	16.0.0
DISTNAME=	openstack_placement-${DISTVERSION}
CATEGORIES=	openstack python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	OpenStack resource provider inventory and allocation service
WWW=		https://docs.openstack.org/placement/latest/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=6.1.1:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}openstack-setuptools>=80.9.0:openstack/py-openstack-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=3.1.1:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}sqlalchemy20>=2.0.0:databases/py-sqlalchemy20@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}keystonemiddleware>=4.18.0:devel/py-keystonemiddleware@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}routes>=2.3.1:www/py-routes@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}webob>=1.8.2:www/py-webob@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}jsonschema>=3.2.0:devel/py-jsonschema@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}requests>=2.25.0:www/py-requests@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.concurrency>=3.26.0:devel/py-oslo.concurrency@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.config>=6.7.0:devel/py-oslo.config@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.context>=2.22.0:devel/py-oslo.context@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.log>=4.3.0:devel/py-oslo.log@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.serialization>=2.25.0:devel/py-oslo.serialization@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.utils>=4.5.0:devel/py-oslo.utils@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.db>=8.6.0:devel/py-oslo.db@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.policy>=6.0.0:devel/py-oslo.policy@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.middleware>=3.31.0:devel/py-oslo.middleware@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.upgradecheck>=1.3.0:devel/py-oslo.upgradecheck@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-resource-classes>=1.1.0:openstack/py-os-resource-classes@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-traits>=3.9.0:openstack/py-os-traits@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}microversion-parse>=0.2.1:devel/py-microversion-parse@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}gunicorn>=26.2.0:www/py-gunicorn@${PY_FLAVOR}

USES=		python:3.11+
USE_PYTHON=	autoplist concurrent pep517
NO_ARCH=	yes
CONFLICTS_INSTALL=	py??-openstack-placement-*

PLACEMENT_ETCDIR=	${PREFIX}/etc/placement
PLIST_FILES=	"@sample(root,placement,0640) etc/placement/placement.conf.sample" \
		"@dir(placement,placement,0750) /var/db/placement" \
		"@dir(root,placement,0750) /var/log/placement" \
		"@sample etc/newsyslog.conf.d/placement.conf.sample"
SUB_FILES=	placement.conf.sample pkg-message
# placement-manage runs before the first start of the service, and logs too.
PLIST_FILES+=	"@postexec [ -e /var/log/placement/placement.log ] || install -o placement -g placement -m 0640 /dev/null /var/log/placement/placement.log"
SUB_LIST=	PYTHON_CMD=${PYTHON_CMD} USERS=${USERS} GROUPS=${GROUPS}
USE_RC_SUBR=	placement
USERS=		placement
GROUPS=		placement

OPENSTACK_BUILD_SITE?=	${LOCALBASE}/share/openstack-build/${PYTHON_VER}/lib/python${PYTHON_VER}/site-packages
MAKE_ENV+=	PYTHONPATH=${OPENSTACK_BUILD_SITE}

post-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d
	${INSTALL_DATA} ${FILESDIR}/newsyslog.conf ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d/placement.conf.sample
	${MKDIR} ${STAGEDIR}${PLACEMENT_ETCDIR} ${STAGEDIR}/var/db/placement \
		${STAGEDIR}/var/log/placement
	${INSTALL_DATA} ${WRKDIR}/placement.conf.sample ${STAGEDIR}${PLACEMENT_ETCDIR}/placement.conf.sample

.include <bsd.port.mk>
