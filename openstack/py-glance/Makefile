PORTNAME=	glance
DISTVERSION=	33.0.0
CATEGORIES=	openstack python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	OpenStack image service
WWW=		https://docs.openstack.org/glance/latest/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=6.1.1:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}openstack-setuptools>=80.9.0:openstack/py-openstack-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
# oslo.service[threading] additionally requires cotyledon.
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=3.1.1:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}defusedxml>=0.7.1:devel/py-defusedxml@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}sqlalchemy20>=2.0.0:databases/py-sqlalchemy20@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pastedeploy>=1.5.0:www/py-pastedeploy@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}routes>=2.3.1:www/py-routes@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}webob>=1.8.1:www/py-webob@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}alembic>=0.9.6:databases/py-alembic@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}httplib2>=0.9.1:www/py-httplib2@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.config>=8.1.0:devel/py-oslo.config@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.concurrency>=4.5.1:devel/py-oslo.concurrency@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.context>=2.22.0:devel/py-oslo.context@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.upgradecheck>=1.3.0:devel/py-oslo.upgradecheck@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.utils>=7.4.0:devel/py-oslo.utils@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}stevedore>3.0.0:devel/py-stevedore@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}taskflow>=4.0.0:devel/py-taskflow@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}keystoneauth1>=3.4.0:devel/py-keystoneauth1@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}keystonemiddleware>=5.1.0:devel/py-keystonemiddleware@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wsme>=0.8.0:devel/py-wsme@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}prettytable>=0.7.1:devel/py-prettytable@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}Paste>=2.0.2:www/py-paste@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}jsonschema>=3.2.0:devel/py-jsonschema@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}python-keystoneclient>=3.8.0:net/py-python-keystoneclient@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.db>=5.0.0:devel/py-oslo.db@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.i18n>=5.0.0:devel/py-oslo.i18n@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.limit>=1.6.0:devel/py-oslo.limit@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.log>=4.5.0:devel/py-oslo.log@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.messaging>9.0.0:devel/py-oslo.messaging@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.middleware>=3.31.0:devel/py-oslo.middleware@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.reports>=3.2.0:devel/py-oslo.reports@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.policy>=6.0.0:devel/py-oslo.policy@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}osprofiler>=1.4.0:devel/py-osprofiler@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}debtcollector>=1.19.0:devel/py-debtcollector@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}cryptography>=2.6.1:security/py-cryptography@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}cursive>=0.2.1:devel/py-cursive@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}castellan>=0.17.0:devel/py-castellan@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}requests>=2.18.0:www/py-requests@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}glance-store>=5.3.0:devel/py-glance-store@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.service>=4.2.0:devel/py-oslo.service@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}cotyledon>=2.2.0:openstack/py-cotyledon@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}gunicorn>=26.2.0:www/py-gunicorn@${PY_FLAVOR}

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}oslo.config>=8.1.0:devel/py-oslo.config@${PY_FLAVOR}

USES=		python:3.11+
USE_PYTHON=	autoplist concurrent pep517
NO_ARCH=	yes
CONFLICTS_INSTALL=	py??-glance-*
USE_RC_SUBR=	glance-api
USERS=		glance
GROUPS=		glance
SUB_FILES=	pkg-message
# glance-manage runs before the first start of the service, and logs too.
PLIST_FILES+=	"@postexec [ -e /var/log/glance/glance-api.log ] || install -o glance -g glance -m 0640 /dev/null /var/log/glance/glance-api.log"
SUB_LIST=	PYTHON_CMD=${PYTHON_CMD} USERS=${USERS} GROUPS=${GROUPS}
PLIST_FILES+=	"@dir(glance,glance,0750) /var/db/glance" \
		"@dir(glance,glance,0750) /var/db/glance/images" \
		"@dir(glance,glance,0750) /var/db/glance/staging" \
		"@dir(glance,glance,0750) /var/db/glance/tasks" \
		"@dir(root,glance,0750) /var/log/glance" \
		"@sample etc/newsyslog.conf.d/glance.conf.sample"
GLANCE_ETCDIR=	${PREFIX}/etc/glance
GLANCE_CONFS=	glance-api.conf glance-cache.conf glance-manage.conf glance-scrubber.conf glance-api-paste.ini
GLANCE_METADEFS=	cim-processor-allocation-setting-data.json cim-resource-allocation-setting-data.json cim-storage-allocation-setting-data.json cim-virtual-system-setting-data.json compute-aggr-disk-filter.json compute-aggr-iops-filter.json compute-aggr-num-instances.json compute-cpu-pinning.json compute-guest-memory-backing.json compute-guest-shutdown.json compute-host-capabilities.json compute-hypervisor.json compute-instance-data.json compute-libvirt-image.json compute-libvirt.json compute-quota.json compute-randomgen.json compute-vcputopology.json compute-vmware-flavor.json compute-vmware-quota-flavor.json compute-vmware.json compute-vtpm-hw.json compute-vtpm.json compute-watchdog.json compute-xenapi.json glance-common-image-props.json image-signature-verification.json operating-system.json software-databases.json software-runtimes.json software-webservers.json storage-volume-type.json
.for f in ${GLANCE_CONFS}
PLIST_FILES+=	"@sample(root,glance,0640) etc/glance/${f}.sample"
.endfor
.for f in ${GLANCE_METADEFS}
PLIST_FILES+=	"@sample etc/glance/metadefs/${f}.sample"
.endfor

OPENSTACK_BUILD_SITE?=	${LOCALBASE}/share/openstack-build/${PYTHON_VER}/lib/python${PYTHON_VER}/site-packages
MAKE_ENV+=	PYTHONPATH=${OPENSTACK_BUILD_SITE}

post-patch:
	@${REINPLACE_CMD} "s|sample_default='keystone'|default='keystone'|" ${WRKSRC}/glance/common/config.py
	@${REINPLACE_CMD} "s|^#flavor = keystone$$|flavor = keystone|" ${WRKSRC}/etc/glance-api.conf
	@${REINPLACE_CMD} "s|/etc/glance|${GLANCE_ETCDIR}|g" ${WRKSRC}/glance/common/wsgi_app.py ${WRKSRC}/glance/db/sqlalchemy/metadata.py
	@${REINPLACE_CMD} "s|/etc/glance|${GLANCE_ETCDIR}|g" ${WRKSRC}/etc/glance-api.conf ${WRKSRC}/etc/glance-cache.conf ${WRKSRC}/etc/glance-scrubber.conf ${WRKSRC}/etc/glance-api-paste.ini

post-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d
	${INSTALL_DATA} ${FILESDIR}/newsyslog.conf ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d/glance.conf.sample
	${MKDIR} ${STAGEDIR}${GLANCE_ETCDIR}/metadefs ${STAGEDIR}/var/log/glance \
		${STAGEDIR}/var/db/glance/images ${STAGEDIR}/var/db/glance/staging \
		${STAGEDIR}/var/db/glance/tasks
.for f in ${GLANCE_CONFS}
	${INSTALL_DATA} ${WRKSRC}/etc/${f} ${STAGEDIR}${GLANCE_ETCDIR}/${f}.sample
.endfor
.for f in ${GLANCE_METADEFS}
	${INSTALL_DATA} ${WRKSRC}/etc/metadefs/${f} ${STAGEDIR}${GLANCE_ETCDIR}/metadefs/${f}.sample
.endfor

do-test:
	${PYTHON_CMD} ${FILESDIR}/test-safe-defaults.py ${STAGEDIR}${PREFIX} ${STAGEDIR}${PYTHON_SITELIBDIR} ${PREFIX}

.include <bsd.port.mk>
