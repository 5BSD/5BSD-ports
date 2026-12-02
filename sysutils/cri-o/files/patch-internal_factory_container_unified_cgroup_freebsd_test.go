--- internal/factory/container/container_test.go
+++ internal/factory/container/container_test.go
@@ -374,6 +374,10 @@
 
 			// When
 			Expect(sut.SetConfig(config, sboxConfig)).To(Succeed())
+			if runtime.GOOS == "freebsd" {
+				Expect(sut.AddUnifiedResourcesFromAnnotations(annotationsMap)).To(MatchError("unified cgroup resources are unsupported on FreeBSD"))
+				return
+			}
 			Expect(sut.AddUnifiedResourcesFromAnnotations(annotationsMap)).To(Succeed())
 
 			// Then
@@ -401,6 +405,10 @@
 
 			// Then
 			spec := sut.Spec()
+			if runtime.GOOS == "freebsd" {
+				Expect(spec.Config.Linux).To(BeNil())
+				return
+			}
 			Expect(spec).To(Not(BeNil()))
 			Expect(spec.Config.Linux.Resources.Unified["memory.max"]).To(Equal(""))
