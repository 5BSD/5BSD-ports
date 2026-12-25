PORTNAME=	keystone
DISTVERSION=	30.0.0
CATEGORIES=	openstack python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	OpenStack identity service
WWW=		https://docs.openstack.org/keystone/latest/

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=6.1.1:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}openstack-setuptools>=80.9.0:openstack/py-openstack-setuptools@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}wheel>=0:devel/py-wheel@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pbr>=2.0.0:devel/py-pbr@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}webob>=1.7.1:www/py-webob@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}flask>=1.0.2:www/py-flask@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}Flask-RESTful>=0.3.5:www/py-flask-restful@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}cryptography>=2.7:security/py-cryptography@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}sqlalchemy20>=2.0.0:databases/py-sqlalchemy20@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}stevedore>=1.20.0:devel/py-stevedore@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}python-keystoneclient>=3.8.0:net/py-python-keystoneclient@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}keystonemiddleware>=7.0.0:devel/py-keystonemiddleware@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}bcrypt>=3.1.3:security/py-bcrypt@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.cache>=1.26.0:devel/py-oslo.cache@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.config>=6.8.0:devel/py-oslo.config@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.context>=2.22.0:devel/py-oslo.context@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.messaging>=5.29.0:devel/py-oslo.messaging@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.db>=6.0.0:devel/py-oslo.db@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.i18n>=3.15.3:devel/py-oslo.i18n@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.log>=3.44.0:devel/py-oslo.log@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.middleware>=3.31.0:devel/py-oslo.middleware@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.policy>=4.5.0:devel/py-oslo.policy@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.serialization>2.19.1:devel/py-oslo.serialization@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.upgradecheck>=1.3.0:devel/py-oslo.upgradecheck@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oslo.utils>=3.33.0:devel/py-oslo.utils@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}oauthlib>=0.6.2:security/py-oauthlib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pycadf>2.0.0:devel/py-pycadf@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pysaml2>=5.0.0:security/py-pysaml2@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyjwt>=1.6.1:www/py-pyjwt@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}dogpile.cache>=1.0.2:devel/py-dogpile.cache@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}jsonschema>=3.2.0:devel/py-jsonschema@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}msgpack>=0.5.0:devel/py-msgpack@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}osprofiler>=1.4.0:devel/py-osprofiler@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}werkzeug>=0.15.0:www/py-werkzeug@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}gunicorn>=26.2.0:www/py-gunicorn@${PY_FLAVOR}

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}oslo.config>=6.8.0:devel/py-oslo.config@${PY_FLAVOR}

USES=		python:3.11+
USE_PYTHON=	autoplist concurrent pep517
NO_ARCH=	yes

KEYSTONE_ETCDIR=	${PREFIX}/etc/keystone
PLIST_FILES=	"@sample etc/keystone/sso_callback_template.html.sample" \
		"@sample(root,keystone,0640) etc/keystone/keystone.conf.sample" \
		"@dir(keystone,keystone,0750) /var/db/keystone" \
		"@dir(root,keystone,0750) /var/log/keystone" \
		"@sample etc/newsyslog.conf.d/keystone.conf.sample"
CONFLICTS_INSTALL=	py??-keystone-*
SUB_FILES=	keystone.conf.sample pkg-message
# keystone-manage runs before the first start of the service, and logs too.
PLIST_FILES+=	"@postexec [ -e /var/log/keystone/keystone.log ] || install -o keystone -g keystone -m 0640 /dev/null /var/log/keystone/keystone.log"
SUB_LIST=	PYTHON_CMD=${PYTHON_CMD} USERS=${USERS} GROUPS=${GROUPS}
USE_RC_SUBR=	keystone
USERS=		keystone
GROUPS=		keystone

PORTDOCS=	README.5BSD

OPTIONS_DEFINE=	DOCS LDAP
LDAP_RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}python-ldap>=3.0.0:net/py-python-ldap@${PY_FLAVOR} \
			${PYTHON_PKGNAMEPREFIX}ldappool>=2.3.1:net/py-ldappool@${PY_FLAVOR}

OPENSTACK_BUILD_SITE?=	${LOCALBASE}/share/openstack-build/${PYTHON_VER}/lib/python${PYTHON_VER}/site-packages
MAKE_ENV+=	PYTHONPATH=${OPENSTACK_BUILD_SITE}

post-patch:
	@${REINPLACE_CMD} "s|/etc/keystone|${KEYSTONE_ETCDIR}|g" \
		${WRKSRC}/keystone/conf/jwt_tokens.py \
		${WRKSRC}/keystone/conf/federation.py \
		${WRKSRC}/keystone/conf/fernet_receipts.py \
		${WRKSRC}/keystone/conf/identity.py \
		${WRKSRC}/keystone/conf/fernet_tokens.py \
		${WRKSRC}/keystone/conf/saml.py \
		${WRKSRC}/keystone/conf/credential.py \
		${WRKSRC}/keystone/conf/constants.py

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${.CURDIR}/README.5BSD ${STAGEDIR}${DOCSDIR}

post-install:
	${MKDIR} ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d
	${INSTALL_DATA} ${FILESDIR}/newsyslog.conf ${STAGEDIR}${PREFIX}/etc/newsyslog.conf.d/keystone.conf.sample
	${MKDIR} ${STAGEDIR}${KEYSTONE_ETCDIR} ${STAGEDIR}/var/db/keystone \
		${STAGEDIR}/var/log/keystone
	${INSTALL_DATA} ${WRKSRC}/etc/sso_callback_template.html ${STAGEDIR}${KEYSTONE_ETCDIR}/sso_callback_template.html.sample
	${INSTALL_DATA} ${WRKDIR}/keystone.conf.sample ${STAGEDIR}${KEYSTONE_ETCDIR}/keystone.conf.sample

do-test:
	${PYTHON_CMD} ${FILESDIR}/test-config-paths.py ${STAGEDIR}${PREFIX} ${STAGEDIR}${PYTHON_SITELIBDIR} ${PREFIX}

.include <bsd.port.mk>
