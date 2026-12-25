PORTNAME=	neutron
DISTVERSION=	29.0.0
CATEGORIES=	openstack python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	OpenStack networking service
WWW=		https://docs.openstack.org/neutron/latest/

# Only the server is supported: its HTTP, RPC and periodic services.  The
# agents in this package are made for Linux.

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=6.1.1:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}openstack-setuptools>=80.9.0:openstack/py-openstack-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
# oslo.service[threading] requires cotyledon in addition to its base port.
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}neutron-lib>=5.0.0:openstack/py-neutron-lib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-ken>=4.2.1:openstack/py-os-ken@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}cotyledon>=2.2.0:openstack/py-cotyledon@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pbr>=6.0.0:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}Paste>=2.0.2:www/py-paste@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pastedeploy>=1.5.0:www/py-pastedeploy@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}routes>=2.3.1:www/py-routes@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}debtcollector>=1.19.0:devel/py-debtcollector@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}decorator>=4.1.0:devel/py-decorator@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pecan>=1.4.0:www/py-pecan@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}httplib2>=0.22.0:www/py-httplib2@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}requests>=2.32.3:www/py-requests@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}Jinja2>=2.10:devel/py-Jinja2@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}keystonemiddleware>=5.1.0:devel/py-keystonemiddleware@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}netaddr>=0.7.18:net/py-netaddr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}tenacity>=6.0.0:devel/py-tenacity@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}sqlalchemy20>=2.0.0:databases/py-sqlalchemy20@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}webob>=1.8.2:www/py-webob@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}keystoneauth1>=3.14.0:devel/py-keystoneauth1@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}alembic>=1.18.1:databases/py-alembic@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}stevedore>=2.0.1:devel/py-stevedore@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.cache>=1.26.0:devel/py-oslo.cache@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.concurrency>=3.26.0:devel/py-oslo.concurrency@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.config>=10.2.0:devel/py-oslo.config@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.context>=2.22.0:devel/py-oslo.context@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.db>=4.44.0:devel/py-oslo.db@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.i18n>=3.20.0:devel/py-oslo.i18n@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.log>=5.3.0:devel/py-oslo.log@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.messaging>=7.0.0:devel/py-oslo.messaging@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.middleware>=3.31.0:devel/py-oslo.middleware@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.policy>=6.0.0:devel/py-oslo.policy@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.privsep>=2.3.0:devel/py-oslo.privsep@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.reports>=1.18.0:devel/py-oslo.reports@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.rootwrap>=5.15.0:devel/py-oslo.rootwrap@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.serialization>=5.5.0:devel/py-oslo.serialization@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.service>=4.2.1:devel/py-oslo.service@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.upgradecheck>=1.3.0:devel/py-oslo.upgradecheck@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.utils>=7.3.0:devel/py-oslo.utils@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.versionedobjects>=1.35.1:devel/py-oslo.versionedobjects@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}osprofiler>=2.3.0:devel/py-osprofiler@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-resource-classes>=1.1.0:openstack/py-os-resource-classes@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}ovs>3.3.0:devel/py-ovs@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}ovsdbapp>=2.18.0:devel/py-ovsdbapp@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}psutil>=6.1.0:sysutils/py-psutil@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyroute2>=0.7.3:net/py-pyroute2@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyopenssl>=17.1.0:security/py-pyopenssl@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}python-novaclient>=9.1.0:net/py-python-novaclient@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}openstacksdk>=0.31.2:devel/py-openstacksdk@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}python-designateclient>=2.7.0:net/py-python-designateclient@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-vif>=3.1.0:devel/py-os-vif@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}futurist>=1.2.0:devel/py-futurist@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}tooz>=1.58.0:devel/py-tooz@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}gunicorn>=26.2.0:www/py-gunicorn@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pymysql>=0.8.0:databases/py-pymysql@${PY_FLAVOR}

# pyroute2 and other networking requirements need a 5BSD implementation.
# Neutron supports only MySQL/MariaDB (PostgreSQL support was dropped and
# its migrations do not run on SQLite); PyMySQL is the upstream driver.

USES=		python:3.11+
USE_PYTHON=	autoplist concurrent pep517
NO_ARCH=	yes

# Use the private build backend; the system setuptools remains unchanged.
OPENSTACK_BUILD_SITE?=	${LOCALBASE}/share/openstack-build/${PYTHON_VER}/lib/python${PYTHON_VER}/site-packages
MAKE_ENV+=	PYTHONPATH=${OPENSTACK_BUILD_SITE}

OPTIONS_DEFINE=	FABRIC
FABRIC_DESC=	Port binding for the network fabric of 5BSD
# Not in upstream Neutron: the server's part of networking-5bsd.
FABRIC_EXTRA_PATCHES=	${FILESDIR}/extra-patch-fabric
FABRIC_TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}ddt>=0:devel/py-ddt@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}fixtures>=0:devel/py-fixtures@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslotest>=0:devel/py-oslotest@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}testresources>=0:devel/py-testresources@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}testscenarios>=0:devel/py-testscenarios@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}testtools>=0:devel/py-testtools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}webtest>=0:www/py-webtest@${PY_FLAVOR}

CONFLICTS_INSTALL=	py??-neutron-*
NEUTRON_ETCDIR=	${PREFIX}/etc/neutron
PLIST_FILES=	"@sample(root,neutron,0640) etc/neutron/neutron.conf.sample" \
		"@sample etc/neutron/api-paste.ini.sample" \
		"@sample etc/neutron/plugins/ml2/ml2_conf.ini.sample" \
		"@dir(neutron,neutron,0750) /var/db/neutron" \
		"@dir(neutron,neutron,0750) /var/db/neutron/lock" \
		"@dir(root,neutron,0750) /var/log/neutron" \
		"@sample etc/newsyslog.conf.d/neutron.conf.sample"
SUB_FILES=	neutron.conf.sample pkg-message
# neutron-db-manage runs before the first start of the service, and logs too.
PLIST_FILES+=	"@postexec [ -e /var/log/neutron/neutron-server.log ] || install -o neutron -g neutron -m 0640 /dev/null /var/log/neutron/neutron-server.log"
SUB_LIST=	PYTHON_CMD=${PYTHON_CMD} USERS=${USERS} GROUPS=${GROUPS}
USE_RC_SUBR=	neutron-periodic-workers neutron-rpc-server neutron-server
USERS=		neutron
GROUPS=		neutron

post-patch:
	@${REINPLACE_CMD} "s|NEUTRON_CONF_DIR = '/etc/neutron/'|NEUTRON_CONF_DIR = '${NEUTRON_ETCDIR}/'|" \
		${WRKSRC}/neutron/server/__init__.py

post-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d
	${INSTALL_DATA} ${FILESDIR}/newsyslog.conf ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d/neutron.conf.sample
	${MKDIR} ${STAGEDIR}${NEUTRON_ETCDIR}/plugins/ml2 ${STAGEDIR}/var/db/neutron/lock \
		${STAGEDIR}/var/log/neutron
	${INSTALL_DATA} ${WRKDIR}/neutron.conf.sample ${STAGEDIR}${NEUTRON_ETCDIR}/neutron.conf.sample
	${INSTALL_DATA} ${WRKSRC}/etc/neutron/api-paste.ini ${STAGEDIR}${NEUTRON_ETCDIR}/api-paste.ini.sample
	${INSTALL_DATA} ${FILESDIR}/ml2_conf.ini.sample ${STAGEDIR}${NEUTRON_ETCDIR}/plugins/ml2/ml2_conf.ini.sample

# Samples must never overwrite an administrator's configuration.
post-stage:
	@if ${FIND} ${STAGEDIR}${NEUTRON_ETCDIR} -type f ! -name '*.sample' | ${GREP} .; then \
		${ECHO_MSG} "the files above are not installed as samples"; ${FALSE}; \
	fi

# The tests of the FABRIC option's change.
do-test-FABRIC-on:
	@cd ${WRKDIR} && ${SETENV} HOME=${WRKDIR} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} \
		${PYTHON_CMD} -m unittest -k fabric -k 5bsd -k fenced \
		-k update_port_status_if_revision \
		neutron.tests.unit.agent.test_rpc \
		neutron.tests.unit.plugins.ml2.test_plugin \
		neutron.tests.unit.plugins.ml2.test_rpc

.include <bsd.port.mk>
