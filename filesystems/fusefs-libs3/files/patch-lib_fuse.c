--- lib/fuse.c.orig
+++ lib/fuse.c
@@ -2638,6 +2638,11 @@ static void fuse_lib_init(void *data, struct fuse_conn_info *conn)
 	fuse_create_context(f);
 	fuse_set_feature_flag(conn, FUSE_CAP_EXPORT_SUPPORT);
 	fuse_fs_init(f->fs, conn, &f->conf);
+#ifdef __FreeBSD__
+	/* FreeBSD export support requires st_ino to equal the FUSE node ID. */
+	if (f->conf.use_ino)
+		fuse_unset_feature_flag(conn, FUSE_CAP_EXPORT_SUPPORT);
+#endif
 
 	if (f->conf.intr) {
 		if (fuse_init_intr_signal(f->conf.intr_signal,
