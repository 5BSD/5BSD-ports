Use the size_t length required by sysctlbyname on 64-bit systems.
An unsigned int length lets the API read/write beyond the stack object.

--- lib/mount_bsd.c.orig
+++ lib/mount_bsd.c
@@ -207,7 +207,8 @@
 /* Check if kernel is doing init in background */
 static int init_backgrounded(void)
 {
-	unsigned ibg, len;
+	unsigned ibg;
+	size_t len;
 
 	len = sizeof(ibg);
 
