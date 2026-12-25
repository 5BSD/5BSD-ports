PORTNAME=	ply
PORTVERSION=	3.11
PORTREVISION=	2
CATEGORIES=	devel python
MASTER_SITES=	PYPI
PKGNAMEPREFIX=	${PYTHON_PKGNAMEPREFIX}

MAINTAINER=	dbaio@FreeBSD.org
COMMENT=	Python Lex-Yacc
WWW=		http://www.dabeaz.com/ply/

LICENSE=	BSD3CLAUSE

USES=		cpe python
USES+=		shebangfix
USE_PYTHON=	autoplist concurrent distutils
CPE_VENDOR=	dabeaz
NO_ARCH=	yes
SHEBANG_FILES=	example/newclasscalc/calc.py \
		example/classcalc/calc.py

PORTDOCS=	ply.html internal.html

OPTIONS_DEFINE=	DOCS EXAMPLES

post-patch:
	@${REINPLACE_CMD} -e 's|/usr/local/bin/python|${python_CMD}|' \
	    ${WRKSRC}/example/yply/yply.py
	@${REINPLACE_CMD} -e 's/self\.assert_(/self.assertTrue(/g' \
	    ${WRKSRC}/test/testlex.py ${WRKSRC}/test/testyacc.py
	@${FIND} ${WRKSRC} -name \*.bak -delete

post-install-DOCS-on:
	@${MKDIR} ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${WRKSRC}/doc/ply.html ${STAGEDIR}${DOCSDIR}
	${INSTALL_DATA} ${WRKSRC}/doc/internal.html ${STAGEDIR}${DOCSDIR}

post-install-EXAMPLES-on:
	@${MKDIR} ${STAGEDIR}${EXAMPLESDIR}
	cd ${WRKSRC}/example && ${COPYTREE_SHARE} . ${STAGEDIR}${EXAMPLESDIR}

do-test:
	@cd ${WRKSRC}/test && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR} \
	    ${PYTHON_CMD} -c 'import ply.lex, runpy; runpy.run_path("testlex.py", run_name="__main__")'
	@cd ${WRKSRC}/test && ${SETENV} PYTHONPATH=${STAGEDIR}${PYTHONPREFIX_SITELIBDIR} \
	    ${PYTHON_CMD} -c 'import ply.yacc, runpy; runpy.run_path("testyacc.py", run_name="__main__")'

.include <bsd.port.mk>
