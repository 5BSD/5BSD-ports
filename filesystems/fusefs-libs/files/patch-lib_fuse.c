--- lib/fuse.c.orig
+++ lib/fuse.c
@@ -2663,6 +2663,11 @@
 	c->ctx.fuse = f;
 	conn->want |= FUSE_CAP_EXPORT_SUPPORT;
 	fuse_fs_init(f->fs, conn);
+#ifdef __FreeBSD__
+	/* VFS_VGET requires the reported inode to match the FUSE node ID. */
+	if (f->conf.use_ino)
+		conn->want &= ~FUSE_CAP_EXPORT_SUPPORT;
+#endif
 }
 
 void fuse_fs_destroy(struct fuse_fs *fs)
