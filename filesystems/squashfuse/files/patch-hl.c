--- hl.c.orig
+++ hl.c
@@ -75,6 +75,10 @@
 			     ) {
 	sqfs_hl *hl = fuse_get_context()->private_data;
 
+#if FUSE_USE_VERSION >= 30
+	/* Preserve SquashFS inode numbers, including hardlink identity. */
+	cfg->use_ino = 1;
+#endif
 	notify_mount_ready_async(hl->fs.notify_pipe, NOTIFY_SUCCESS);
 
 	return hl;
@@ -92,6 +96,7 @@
 	
 	if (sqfs_stat(fs, &inode, st))
 		return -ENOENT;
+	st->st_ino = inode.base.inode_number;
 	
 	return 0;
 }
@@ -150,6 +155,7 @@
 	while (sqfs_dir_next(fs, &dir, &entry, &err)) {
 		sqfs_off_t doff = sqfs_dentry_next_offset(&entry);
 		st.st_mode = sqfs_dentry_mode(&entry);
+		st.st_ino = sqfs_dentry_inode_num(&entry);
 		if (filler(buf, sqfs_dentry_name(&entry), &st, doff
 #if FUSE_USE_VERSION >= 30
 			   , 0
