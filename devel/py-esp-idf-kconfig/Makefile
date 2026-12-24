PORTNAME=	esp-idf-kconfig
DISTVERSION=	3.15.0
DISTNAME=	esp_idf_kconfig-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
DISTFILES=	${DISTNAME}${EXTRACT_SUFX}
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	Kconfig tooling for Espressif IoT Development Framework
WWW=		https://github.com/espressif/esp-idf-kconfig

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools>0:devel/py-setuptools@${PY_FLAVOR}
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}esp-pylib>=1.1.0:devel/py-esp-pylib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}click>=8<9:devel/py-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click>=1.7<2:devel/py-rich-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}pyparsing>=0:devel/py-pyparsing@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}textual>=1.0.0:textproc/py-textual@${PY_FLAVOR}

TEST_DEPENDS=	${PYTHON_PKGNAMEPREFIX}pytest>=7:devel/py-pytest@${PY_FLAVOR}

USES=		python:3.10+
USE_GITHUB=	nodefault
GH_TUPLE=	espressif:esp-idf-kconfig:3ce06d595d01518ce9930fa3f8b7b8b449d1dba8:upstreamtests
USE_PYTHON=	autoplist pep517
NO_ARCH=	yes

do-test:
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} -m kconfgen \
	    --kconfig ${FILESDIR}/Kconfig.smoke \
	    --output config ${WRKDIR}/sdkconfig.smoke \
	    --output header ${WRKDIR}/sdkconfig.smoke.h
	${GREP} -q '^CONFIG_ENABLE_FEATURE=y$$' ${WRKDIR}/sdkconfig.smoke
	${GREP} -q '^CONFIG_BUFFER_SIZE=42$$' ${WRKDIR}/sdkconfig.smoke
	${GREP} -q '^#define CONFIG_BUFFER_SIZE 42$$' ${WRKDIR}/sdkconfig.smoke.h
	cd ${WRKDIR} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} PYTHONDONTWRITEBYTECODE=1 ${PYTHON_CMD} -m pytest -q --import-mode=importlib ${WRKSRC_upstreamtests}/test/kconfiglib/test_expression.py ${WRKSRC_upstreamtests}/test/kconfiglib/test_parser_version.py

.include <bsd.port.mk>
