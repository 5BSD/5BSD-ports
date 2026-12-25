PORTNAME=	networking-5bsd
DISTVERSION=	1.0.0
CATEGORIES=	openstack python
MASTER_SITES=	# none
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}
DISTFILES=	# none

MAINTAINER=	ports@5bsd.org
COMMENT=	Neutron and os-vif drivers for the network fabric of 5BSD
WWW=		https://github.com/5BSD/5BSD-ports

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}openstack-setuptools>=80.9.0:openstack/py-openstack-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
# neutron must have its FABRIC option on.
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}neutron>=29.0.0:openstack/py-neutron@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}neutron-lib>=5.0.0:openstack/py-neutron-lib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}os-vif>=5.3.0:devel/py-os-vif@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.config>=9.3.0:devel/py-oslo.config@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.log>=4.6.1:devel/py-oslo.log@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.messaging>=18.3.0:devel/py-oslo.messaging@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.service>=4.8.0:devel/py-oslo.service@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.versionedobjects>=1.35.1:devel/py-oslo.versionedobjects@${PY_FLAVOR}

USES=		python:3.11+
USE_PYTHON=	autoplist pep517
USE_RC_SUBR=	neutron-5bsd-agent
NO_ARCH=	yes

# The agent has its own account: it never needs Neutron's database.
USERS=		neutron5bsd
GROUPS=		neutron5bsd

SUB_FILES=	5bsd_agent.ini.sample pkg-message
SUB_LIST=	USERS=${USERS} GROUPS=${GROUPS}
PLIST_FILES=	"@sample(root,neutron5bsd,0640) etc/neutron/5bsd_agent.ini.sample" \
		"@dir(neutron5bsd,neutron5bsd,0750) /var/db/neutron-5bsd" \
		"@dir(root,neutron5bsd,0750) /var/log/neutron-5bsd" \
		"@sample etc/newsyslog.conf.d/networking-5bsd.conf.sample"
PORTDOCS=	README.5BSD

OPTIONS_DEFINE=	DOCS

OPENSTACK_BUILD_SITE?=	${LOCALBASE}/share/openstack-build/${PYTHON_VER}/lib/python${PYTHON_VER}/site-packages
MAKE_ENV+=	PYTHONPATH=${OPENSTACK_BUILD_SITE}

do-extract:
	@${MKDIR} ${WRKSRC}
	(cd ${FILESDIR}/src && ${COPYTREE_SHARE} . ${WRKSRC})

post-install:
	@${MKDIR} ${STAGEDIR}${PREFIX}/etc/neutron ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d \
		${STAGEDIR}/var/db/neutron-5bsd ${STAGEDIR}/var/log/neutron-5bsd
	${INSTALL_DATA} ${WRKDIR}/5bsd_agent.ini.sample ${STAGEDIR}${PREFIX}/etc/neutron
	${INSTALL_DATA} ${FILESDIR}/newsyslog.conf ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d/networking-5bsd.conf.sample

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${.CURDIR}/README.5BSD ${STAGEDIR}${DOCSDIR}

do-test:
	@cd ${WRKDIR} && ${SETENV} HOME=${WRKDIR} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} \
		${PYTHON_CMD} -m unittest discover \
		-t ${STAGEDIR}${PYTHON_SITELIBDIR} \
		-s ${STAGEDIR}${PYTHON_SITELIBDIR}/networking_5bsd/tests

.include <bsd.port.mk>
