--- pkg/proxy/pf/proxier.go.orig
+++ pkg/proxy/pf/proxier.go
@@ -526,7 +526,7 @@
 			}
 			klog.Infof("EOF")
 		}
-		input := proxier.pfData.Bytes()
+		input := []byte(labelPFRuleGeneration("cni-rdr/"+svcInfo.anchorName, proxier.pfData.String()))
 		cmd := proxier.exec.Command("pfctl", "-a", "cni-rdr/"+svcInfo.anchorName, "-f", "-")
 		cmd.SetStdin(bytes.NewReader(input))
 		output, err := cmd.CombinedOutput()
