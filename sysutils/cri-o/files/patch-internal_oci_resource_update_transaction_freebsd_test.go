--- /dev/null
+++ internal/oci/resource_update_transaction_freebsd_test.go
@@ -0,0 +1,81 @@
+//go:build freebsd
+
+package oci
+
+import (
+	"errors"
+	"testing"
+)
+
+func assertResourceGuardHeld(t *testing.T, g *resourceUpdateGuard) {
+	t.Helper()
+	if g.mu.TryLock() {
+		g.mu.Unlock()
+		t.Fatal("resource transaction guard is not held")
+	}
+}
+
+func assertResourceGuardReleased(t *testing.T, g *resourceUpdateGuard) {
+	t.Helper()
+	if !g.mu.TryLock() {
+		t.Fatal("resource transaction guard leaked")
+	}
+	g.mu.Unlock()
+}
+
+func TestResourceUpdatePublishesUnderSameGuard(t *testing.T) {
+	var g, other resourceUpdateGuard
+	applied, published := false, false
+	err := g.update(func() error {
+		assertResourceGuardHeld(t, &g)
+		assertResourceGuardReleased(t, &other)
+		applied = true
+		return nil
+	}, func() {
+		assertResourceGuardHeld(t, &g)
+		if !applied {
+			t.Fatal("published before application")
+		}
+		published = true
+	})
+	if err != nil || !published {
+		t.Fatalf("update: %v; published: %v", err, published)
+	}
+	assertResourceGuardReleased(t, &g)
+}
+
+func TestResourceUpdateFailureDoesNotPublish(t *testing.T) {
+	var g resourceUpdateGuard
+	want := errors.New("runtime or persistence failure")
+	published := false
+	err := g.update(func() error {
+		assertResourceGuardHeld(t, &g)
+		return want
+	}, func() { published = true })
+	if err != want || published {
+		t.Fatalf("error: %v; published: %v", err, published)
+	}
+	assertResourceGuardReleased(t, &g)
+}
+
+func TestResourceUpdatePanicReleasesGuard(t *testing.T) {
+	for _, phase := range []string{"apply", "publish"} {
+		t.Run(phase, func(t *testing.T) {
+			var g resourceUpdateGuard
+			func() {
+				defer func() {
+					if recover() != phase {
+						t.Error("expected injected panic")
+					}
+				}()
+				_ = g.update(func() error {
+					if phase == "apply" {
+						panic(phase)
+					}
+					return nil
+				}, func() { panic(phase) })
+			}()
+			assertResourceGuardReleased(t, &g)
+		})
+	}
+}
