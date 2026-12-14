PORTNAME=	esp-idf-nvs-partition-gen
DISTVERSION=	0.4.0
DISTNAME=	esp_idf_nvs_partition_gen-${DISTVERSION}
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	ports@5bsd.org
COMMENT=	ESP-IDF non-volatile storage partition image generator
WWW=		https://github.com/espressif/esp-idf-nvs-partition-gen

LICENSE=	APACHE20
LICENSE_FILE=	${WRKSRC}/LICENSE

BUILD_DEPENDS=	${PYTHON_PKGNAMEPREFIX}setuptools>0:devel/py-setuptools@${PY_FLAVOR}
# cryptography carries PORTEPOCH=1.
RUN_DEPENDS=	${PYTHON_PKGNAMEPREFIX}cryptography>=43,1:security/py-cryptography@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}esp-pylib>=1.1.0:devel/py-esp-pylib@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}click>=8<9:devel/py-click@${PY_FLAVOR} \
		${PYTHON_PKGNAMEPREFIX}rich-click>=1.7<2:devel/py-rich-click@${PY_FLAVOR}

USES=		python:3.10+
USE_PYTHON=	autoplist pep517
NO_ARCH=	yes

do-test:
	cd ${WRKDIR} && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} -m unittest discover -s ${WRKSRC}/tests
	${MKDIR} ${WRKDIR}/nvs-smoke
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} -m esp_idf_nvs_partition_gen generate ${FILESDIR}/nvs-smoke.csv plain.bin 0x3000 --outdir ${WRKDIR}/nvs-smoke
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} -m esp_idf_nvs_partition_gen encrypt ${FILESDIR}/nvs-smoke.csv encrypted.bin 0x3000 --keygen --keyfile key.bin --outdir ${WRKDIR}/nvs-smoke
	${SETENV} PYTHONPATH=${STAGEDIR}${PYTHON_SITELIBDIR} ${PYTHON_CMD} -m esp_idf_nvs_partition_gen decrypt ${WRKDIR}/nvs-smoke/encrypted.bin ${WRKDIR}/nvs-smoke/keys/key.bin decrypted.bin --outdir ${WRKDIR}/nvs-smoke
	/usr/bin/cmp ${WRKDIR}/nvs-smoke/plain.bin ${WRKDIR}/nvs-smoke/decrypted.bin

.include <bsd.port.mk>
