--- src/share/poudriere/common.sh.orig
+++ src/share/poudriere/common.sh
@@ -8978,7 +8978,22 @@
 : ${RESTRICT_NETWORKING:=yes}
 : ${DISALLOW_NETWORKING:=no}
 : ${TRIM_ORPHANED_BUILD_DEPS:=yes}
-: ${USE_PROCFS:=yes}
+# Mount procfs in the jails only when this kernel provides it, compiled in
+# or as a module; 5BSD has no procfs.
+if [ -z "${USE_PROCFS-}" ]; then
+	USE_PROCFS=no
+	if lsvfs 2>/dev/null | awk '$1 == "procfs" { found = 1 } END { exit !found }'; then
+		USE_PROCFS=yes
+	else
+		for _dir in $(sysctl -n kern.module_path | tr ";" " "); do
+			if [ -f "${_dir}/procfs.ko" ]; then
+				USE_PROCFS=yes
+				break
+			fi
+		done
+		unset _dir
+	fi
+fi
 : ${USE_FDESCFS:=yes}
 : ${IMMUTABLE_BASE:=no}
 : ${PKG_REPO_LIST_FILES:=no}
