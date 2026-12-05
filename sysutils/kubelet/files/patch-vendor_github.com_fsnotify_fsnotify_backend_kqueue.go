--- vendor/github.com/fsnotify/fsnotify/backend_kqueue.go.orig
+++ vendor/github.com/fsnotify/fsnotify/backend_kqueue.go
@@ -20,9 +20,11 @@
 	Events chan Event
 	Errors chan error
 
-	kq        int    // File descriptor (as returned by the kqueue() syscall).
-	closepipe [2]int // Pipe used for closing kq.
-	watches   *watches
+	kq         int    // File descriptor (as returned by the kqueue() syscall).
+	closepipe  [2]int // Pipe used for closing kq.
+	watches    *watches
+	dirsMu     sync.Mutex
+	dirEntries map[string]map[string]struct{}
 }
 
 type (
@@ -191,12 +193,13 @@
 	}
 
 	w := &kqueue{
-		shared:    newShared(ev, errs),
-		Events:    ev,
-		Errors:    errs,
-		kq:        kq,
-		closepipe: closepipe,
-		watches:   newWatches(),
+		shared:     newShared(ev, errs),
+		Events:     ev,
+		Errors:     errs,
+		kq:         kq,
+		closepipe:  closepipe,
+		watches:    newWatches(),
+		dirEntries: make(map[string]map[string]struct{}),
 	}
 
 	go w.readEvents()
@@ -486,6 +489,9 @@
 			event := w.newEvent(path.name, path.linkName, mask)
 
 			if event.Has(Rename) || event.Has(Remove) {
+				if !w.removeDirEntry(event.Name) {
+					continue
+				}
 				w.remove(event.Name, false)
 				w.watches.markSeen(event.Name, false)
 			}
@@ -573,11 +579,17 @@
 		return err
 	}
 
+	entries := make(map[string]struct{}, len(files))
+
 	for _, f := range files {
 		path := filepath.Join(dirPath, f.Name())
 
 		fi, err := f.Info()
 		if err != nil {
+			// The entry may have been removed after ReadDir returned.
+			if errors.Is(err, os.ErrNotExist) {
+				continue
+			}
 			return fmt.Errorf("%q: %w", path, err)
 		}
 
@@ -588,6 +600,9 @@
 			// as a "new" file later (it still shows up in the directory
 			// listing).
 			switch {
+			case errors.Is(err, os.ErrNotExist):
+				// The entry disappeared after its metadata was read.
+				continue
 			case errors.Is(err, unix.EACCES) || errors.Is(err, unix.EPERM):
 				cleanPath = filepath.Clean(path)
 			default:
@@ -595,8 +610,13 @@
 			}
 		}
 
+		entries[path] = struct{}{}
 		w.watches.markSeen(cleanPath, true)
 	}
+
+	w.dirsMu.Lock()
+	w.dirEntries[filepath.Clean(dirPath)] = entries
+	w.dirsMu.Unlock()
 
 	return nil
 }
@@ -616,6 +636,29 @@
 		return fmt.Errorf("fsnotify.dirChange %q: %w", dir, err)
 	}
 
+	dir = filepath.Clean(dir)
+	current := make(map[string]struct{}, len(files))
+	for _, f := range files {
+		current[filepath.Join(dir, f.Name())] = struct{}{}
+	}
+
+	w.dirsMu.Lock()
+	previous := w.dirEntries[dir]
+	w.dirEntries[dir] = current
+	w.dirsMu.Unlock()
+
+	// kqueue cannot watch socket nodes directly. Directory NOTE_WRITE events
+	// therefore provide the only notification when a Unix socket is unlinked.
+	// Diff the directory snapshot so consumers receive the Remove events that
+	// inotify provides for those entries.
+	for path := range previous {
+		if _, exists := current[path]; !exists {
+			if !w.sendEvent(Event{Name: path, Op: Remove}) {
+				return nil
+			}
+		}
+	}
+
 	for _, f := range files {
 		fi, err := f.Info()
 		if err != nil {
@@ -635,6 +678,25 @@
 		}
 	}
 	return nil
+}
+
+// removeDirEntry removes a path from its parent directory snapshot. It returns
+// false when dirChange already observed and reported the deletion, which
+// avoids duplicate Remove events when both vnode watches and the directory
+// snapshot report the same change.
+func (w *kqueue) removeDirEntry(path string) bool {
+	parent := filepath.Dir(path)
+	w.dirsMu.Lock()
+	defer w.dirsMu.Unlock()
+	entries, ok := w.dirEntries[parent]
+	if !ok {
+		return true
+	}
+	if _, exists := entries[path]; !exists {
+		return false
+	}
+	delete(entries, path)
+	return true
 }
 
 // Send a create event if the file isn't already being tracked, and start
