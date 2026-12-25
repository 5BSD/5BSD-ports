--- internal/utils/file/file_test.go.orig
+++ internal/utils/file/file_test.go
@@ -26,3 +26,114 @@
 	require.NoError(t, err)
 	require.Equal(t, data, got)
 }
+
+func requireMode(t *testing.T, path string, want os.FileMode) {
+	t.Helper()
+	info, err := os.Stat(path)
+	require.NoError(t, err)
+	require.Equalf(t, want, info.Mode().Perm(), "mode of %s", path)
+}
+
+// A new secret and every directory made for it belong to the owner alone.
+func TestWriteDirCreatesPrivate(t *testing.T) {
+	root := t.TempDir()
+	dir := filepath.Join(root, "certs", "envoy")
+
+	require.NoError(t, WriteDir([]byte("key"), dir, "tls.key"))
+
+	requireMode(t, filepath.Join(root, "certs"), 0o700)
+	requireMode(t, dir, 0o700)
+	requireMode(t, filepath.Join(dir, "tls.key"), 0o600)
+	entries, err := os.ReadDir(dir)
+	require.NoError(t, err)
+	require.Len(t, entries, 1, "no temporary file is left behind")
+}
+
+// A secret that an earlier version left readable by others, in a directory
+// others can enter, is replaced by a private file in a private directory.
+func TestWriteDirReplacesWiderFile(t *testing.T) {
+	dir := filepath.Join(t.TempDir(), "envoy")
+	require.NoError(t, os.Mkdir(dir, 0o755))
+	require.NoError(t, os.Chmod(dir, 0o755))
+	path := filepath.Join(dir, "tls.key")
+	require.NoError(t, os.WriteFile(path, []byte("old"), 0o644))
+	require.NoError(t, os.Chmod(path, 0o644))
+	old, err := os.Stat(path)
+	require.NoError(t, err)
+
+	require.NoError(t, WriteDir([]byte("new"), dir, "tls.key"))
+
+	requireMode(t, dir, 0o700)
+	requireMode(t, path, 0o600)
+	now, err := os.Stat(path)
+	require.NoError(t, err)
+	require.False(t, os.SameFile(old, now), "the readable file must not be reused")
+	got, err := os.ReadFile(path)
+	require.NoError(t, err)
+	require.Equal(t, []byte("new"), got)
+}
+
+// A write that cannot complete leaves what was at the path and no temporary
+// file.
+func TestWritePrivateFailureLeavesNoTemporary(t *testing.T) {
+	dir := t.TempDir()
+	// A directory in the way makes the final rename fail.
+	path := filepath.Join(dir, "tls.key")
+	require.NoError(t, os.Mkdir(path, 0o700))
+
+	require.Error(t, WritePrivate([]byte("new"), path))
+
+	entries, err := os.ReadDir(dir)
+	require.NoError(t, err)
+	require.Len(t, entries, 1, "the temporary file is removed after a failure")
+	require.True(t, entries[0].IsDir())
+}
+
+// Write reports a failure to store the data.
+func TestWriteReportsError(t *testing.T) {
+	require.Error(t, Write("data", filepath.Join(t.TempDir(), "missing", "file")))
+}
+
+// RestrictPrivate closes what an earlier version left open to other users
+// and does not widen what the owner already restricted.
+func TestRestrictPrivate(t *testing.T) {
+	dir := t.TempDir()
+	wide := filepath.Join(dir, "wide")
+	require.NoError(t, os.WriteFile(wide, []byte("key"), 0o644))
+	require.NoError(t, os.Chmod(wide, 0o644))
+	narrow := filepath.Join(dir, "narrow")
+	require.NoError(t, os.WriteFile(narrow, []byte("key"), 0o400))
+
+	require.NoError(t, RestrictPrivate(wide))
+	require.NoError(t, RestrictPrivate(narrow))
+
+	requireMode(t, wide, 0o600)
+	requireMode(t, narrow, 0o400)
+	require.ErrorIs(t, RestrictPrivate(filepath.Join(dir, "missing")), os.ErrNotExist)
+}
+
+// The re-mode of an existing path never follows a symbolic link: whoever can
+// write the link's directory would otherwise choose the file whose mode
+// changes (review 2 N-L11).
+func TestPrivateModesRefuseSymlinks(t *testing.T) {
+	dir := t.TempDir()
+	target := filepath.Join(dir, "target")
+	require.NoError(t, os.WriteFile(target, []byte("x"), 0o644))
+	require.NoError(t, os.Chmod(target, 0o644)) // whatever the umask
+	link := filepath.Join(dir, "link")
+	require.NoError(t, os.Symlink(target, link))
+	require.Error(t, RestrictPrivate(link))
+
+	targetDir := filepath.Join(dir, "targetdir")
+	require.NoError(t, os.Mkdir(targetDir, 0o755))
+	require.NoError(t, os.Chmod(targetDir, 0o755))
+	linkDir := filepath.Join(dir, "linkdir")
+	require.NoError(t, os.Symlink(targetDir, linkDir))
+	require.Error(t, MkdirPrivate(linkDir))
+
+	for path, want := range map[string]os.FileMode{target: 0o644, targetDir: 0o755} {
+		info, err := os.Stat(path)
+		require.NoError(t, err)
+		require.Equal(t, want, info.Mode().Perm(), "mode of %s changed through a link", path)
+	}
+}
