diff --git a/pkg/agent/catalog/nodeattestor.go b/pkg/agent/catalog/nodeattestor.go
index 97af691..34f1480 100644
--- a/pkg/agent/catalog/nodeattestor.go
+++ b/pkg/agent/catalog/nodeattestor.go
@@ -10,7 +10,6 @@ import (
 	"github.com/spiffe/spire/pkg/agent/plugin/nodeattestor/jointoken"
 	"github.com/spiffe/spire/pkg/agent/plugin/nodeattestor/k8spsat"
 	"github.com/spiffe/spire/pkg/agent/plugin/nodeattestor/sshpop"
-	"github.com/spiffe/spire/pkg/agent/plugin/nodeattestor/tpmdevid"
 	"github.com/spiffe/spire/pkg/agent/plugin/nodeattestor/x509pop"
 	"github.com/spiffe/spire/pkg/common/catalog"
 )
@@ -34,7 +33,7 @@ func (repo *nodeAttestorRepository) Versions() []catalog.Version {
 }
 
 func (repo *nodeAttestorRepository) BuiltIns() []catalog.BuiltIn {
-	return []catalog.BuiltIn{
+	return append([]catalog.BuiltIn{
 		awsiid.BuiltIn(),
 		azuremsi.BuiltIn(),
 		azureimds.BuiltIn(),
@@ -43,9 +42,8 @@ func (repo *nodeAttestorRepository) BuiltIns() []catalog.BuiltIn {
 		jointoken.BuiltIn(),
 		k8spsat.BuiltIn(),
 		sshpop.BuiltIn(),
-		tpmdevid.BuiltIn(),
 		x509pop.BuiltIn(),
-	}
+	}, platformNodeAttestors()...)
 }
 
 type nodeAttestorV1 struct{}
