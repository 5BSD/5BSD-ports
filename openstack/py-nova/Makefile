PORTNAME=	nova
DISTVERSION=	34.1.0
PORTREVISION=	8
CATEGORIES=	openstack python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	OpenStack compute service
WWW=		https://docs.openstack.org/nova/latest/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=6.1.1:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}openstack-setuptools>=80.9.0:openstack/py-openstack-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
# oslo.service[threading] requires cotyledon in addition to its base port.
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}cotyledon>=2.2.0:openstack/py-cotyledon@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pbr>=5.8.0:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}sqlalchemy20>=2.0.0:databases/py-sqlalchemy20@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}decorator>=4.1.0:devel/py-decorator@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}eventlet>=0.30.1:net/py-eventlet@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}Jinja2>=2.10:devel/py-Jinja2@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}keystonemiddleware>=4.20.0:devel/py-keystonemiddleware@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}lxml>=4.5.0:devel/py-lxml@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}routes>=2.3.1:www/py-routes@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}cryptography>=2.7:security/py-cryptography@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}webob>=1.8.2:www/py-webob@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}greenlet>=0.4.15:devel/py-greenlet@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pastedeploy>=1.5.0:www/py-pastedeploy@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}Paste>=2.0.2:www/py-paste@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}prettytable>=0.7.1:devel/py-prettytable@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}alembic>=1.5.0:databases/py-alembic@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}netaddr>=0.7.18:net/py-netaddr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}paramiko>=2.7.1:security/py-paramiko@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}jsonschema>=4.0.0:devel/py-jsonschema@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}python-cinderclient>=4.0.1:net/py-python-cinderclient@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}keystoneauth1>=5.16.0:devel/py-keystoneauth1@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}python-neutronclient>=7.1.0:net/py-python-neutronclient@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}python-glanceclient>=4.7.0:net/py-python-glanceclient@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}requests>=2.25.1:www/py-requests@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}stevedore>=1.20.0:devel/py-stevedore@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}websockify>=0.9.0:devel/py-websockify@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.cache>=1.26.0:devel/py-oslo.cache@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.concurrency>=5.0.1:devel/py-oslo.concurrency@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.config>=9.3.0:devel/py-oslo.config@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.context>=3.4.0:devel/py-oslo.context@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.log>=4.6.1:devel/py-oslo.log@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.limit>=2.9.2:devel/py-oslo.limit@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.reports>=1.18.0:devel/py-oslo.reports@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.serialization>=4.2.0:devel/py-oslo.serialization@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.upgradecheck>=1.3.0:devel/py-oslo.upgradecheck@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.utils>=8.0.0:devel/py-oslo.utils@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.db>=10.0.0:devel/py-oslo.db@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.rootwrap>=5.15.0:devel/py-oslo.rootwrap@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.messaging>=14.1.0:devel/py-oslo.messaging@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.policy>=6.0.0:devel/py-oslo.policy@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.privsep>=3.11.0:devel/py-oslo.privsep@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.i18n>=5.1.0:devel/py-oslo.i18n@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.service>=4.5.0:devel/py-oslo.service@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rfc3986>=1.2.0:www/py-rfc3986@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.middleware>=3.31.0:devel/py-oslo.middleware@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}psutil>=3.2.2:sysutils/py-psutil@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.versionedobjects>=3.12.0:devel/py-oslo.versionedobjects@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-brick>=6.10.0:devel/py-os-brick@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-resource-classes>=1.1.0:openstack/py-os-resource-classes@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-traits>=3.8.0:openstack/py-os-traits@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-vif>=3.1.0:devel/py-os-vif@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}castellan>=0.16.0:devel/py-castellan@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}microversion-parse>=0.2.1:devel/py-microversion-parse@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}tooz>=1.58.0:devel/py-tooz@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}cursive>=0.2.1:devel/py-cursive@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}retrying>=1.3.3:devel/py-retrying@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-service-types>=1.7.0:devel/py-os-service-types@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}python-dateutil>=2.7.0:devel/py-python-dateutil@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}futurist>=3.2.1:devel/py-futurist@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}openstacksdk>=4.4.0:devel/py-openstacksdk@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyyaml>=5.1:devel/py-pyyaml@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}gunicorn>=26.2.0:www/py-gunicorn@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pymysql>=0.8.0:databases/py-pymysql@${PY_FLAVOR}
TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}ddt>=0:devel/py-ddt@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}fixtures>=0:devel/py-fixtures@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslotest>=0:devel/py-oslotest@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}osprofiler>=0:devel/py-osprofiler@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}requests-mock>=0:www/py-requests-mock@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}testresources>=0:devel/py-testresources@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}testscenarios>=0:devel/py-testscenarios@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}testtools>=0:devel/py-testtools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wsgi-intercept>=0:devel/py-wsgi-intercept@${PY_FLAVOR}

USES=		python:3.11+
USE_PYTHON=	autoplist concurrent pep517
NO_ARCH=	yes

# nova-compute uses libvirt's bhyve driver through the Python binding,
# qemu-img to inspect and convert images and mkisofs for config drives; turn
# LIBVIRT off for a host that runs only the control plane.
OPTIONS_DEFINE=		DOCS FABRIC LIBVIRT
OPTIONS_DEFAULT=	LIBVIRT
LIBVIRT_DESC=		nova-compute with libvirt's bhyve driver
FABRIC_DESC=		Ports on the network fabric of 5BSD
LIBVIRT_RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}libvirt>=0:devel/py-libvirt@${PY_FLAVOR} \
			libvirt>=12.10.0_1:devel/libvirt \
			mkisofs:sysutils/cdrtools \
			qemu-img:emulators/qemu@tools
# Not in upstream Nova: the VIF type of networking-5bsd.
FABRIC_IMPLIES=		LIBVIRT
FABRIC_EXTRA_PATCHES=	${FILESDIR}/extra-patch-fabric
FABRIC_RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}networking-5bsd>=1.0.0_2:openstack/py-networking-5bsd@${PY_FLAVOR}

# Use the private build backend; the system setuptools remains unchanged.
OPENSTACK_BUILD_SITE?=	${LOCALBASE}/share/openstack-build/${PYTHON_VER}/lib/python${PYTHON_VER}/site-packages
MAKE_ENV+=	PYTHONPATH=${OPENSTACK_BUILD_SITE}

CONFLICTS_INSTALL=	py??-nova-*
NOVA_ETCDIR=	${PREFIX}/etc/nova
PLIST_FILES=	"@sample(root,nova,0640) etc/nova/nova.conf.sample" \
		"@sample etc/nova/api-paste.ini.sample" \
		"@dir(nova,nova,0750) /var/db/nova" \
		"@dir(nova,nova,0750) /var/db/nova/lock" \
		"@dir(nova,nova,0755) /var/db/nova/instances" \
		"@dir(nova,nova,0750) /var/log/nova"
SUB_FILES=	nova.conf.sample pkg-message
PORTDOCS=	README.5BSD
SUB_LIST=	PYTHON_CMD=${PYTHON_CMD} USERS=${USERS} GROUPS=${GROUPS}
USE_RC_SUBR=	nova-api nova-compute nova-conductor nova-scheduler
USERS=		nova
GROUPS=		nova

post-patch:
	@${REINPLACE_CMD} "s|'OS_NOVA_CONFIG_DIR', '/etc/nova'|'OS_NOVA_CONFIG_DIR', '${NOVA_ETCDIR}'|" \
		${WRKSRC}/nova/api/openstack/wsgi_app.py

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${.CURDIR}/README.5BSD ${STAGEDIR}${DOCSDIR}

post-install:
	${MKDIR} ${STAGEDIR}${NOVA_ETCDIR} ${STAGEDIR}/var/db/nova/lock ${STAGEDIR}/var/db/nova/instances ${STAGEDIR}/var/log/nova
	${INSTALL_DATA} ${WRKDIR}/nova.conf.sample ${STAGEDIR}${NOVA_ETCDIR}/nova.conf.sample
	${INSTALL_DATA} ${WRKSRC}/etc/nova/api-paste.ini ${STAGEDIR}${NOVA_ETCDIR}/api-paste.ini.sample

# Samples must never overwrite an administrator's configuration.
post-stage:
	@if ${FIND} ${STAGEDIR}${NOVA_ETCDIR} -type f ! -name '*.sample' | ${GREP} .; then \
		${ECHO_MSG} "the files above are not installed as samples"; ${FALSE}; \
	fi

# The tests of the changes in files/; the whole suite takes hours.
do-test:
	@cd ${WRKDIR} && ${SETENV} HOME=${WRKDIR} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} \
		${PYTHON_CMD} -m unittest -k bhyve -k bsd -k procfs -k xml_after_plug \
		-k before_device_or_network -k while_the_guest_still_runs \
		-k existing -k without_managed_save \
		nova.tests.unit.network.test_os_vif_util \
		nova.tests.unit.virt.libvirt.test_blockinfo \
		nova.tests.unit.virt.libvirt.test_config \
		nova.tests.unit.virt.libvirt.test_driver \
		nova.tests.unit.virt.libvirt.test_guest \
		nova.tests.unit.virt.libvirt.test_host \
		nova.tests.unit.virt.libvirt.test_vif

.include <bsd.port.mk>
