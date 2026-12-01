--- pkg/kubelet/config/http_test.go.orig	2026-12-01 18:44:44.547737000 +0000
+++ pkg/kubelet/config/http_test.go	2026-12-01 18:45:35.314674000 +0000
@@ -181,7 +181,7 @@
 						Containers: []v1.Container{{
 							Name:                     "1",
 							Image:                    "foo",
-							TerminationMessagePath:   "/dev/termination-log",
+							TerminationMessagePath:   v1.TerminationMessagePathDefault,
 							ImagePullPolicy:          "Always",
 							TerminationMessagePolicy: v1.TerminationMessageReadFile,
 						}},
@@ -251,7 +251,7 @@
 						Containers: []v1.Container{{
 							Name:                     "1",
 							Image:                    "foo",
-							TerminationMessagePath:   "/dev/termination-log",
+							TerminationMessagePath:   v1.TerminationMessagePathDefault,
 							ImagePullPolicy:          "Always",
 							TerminationMessagePolicy: v1.TerminationMessageReadFile,
 						}},
@@ -279,7 +279,7 @@
 						Containers: []v1.Container{{
 							Name:                     "2",
 							Image:                    "bar:bartag",
-							TerminationMessagePath:   "/dev/termination-log",
+							TerminationMessagePath:   v1.TerminationMessagePathDefault,
 							ImagePullPolicy:          "IfNotPresent",
 							TerminationMessagePolicy: v1.TerminationMessageReadFile,
 						}},
