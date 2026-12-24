package receipt

import (
	"errors"
	"os"
	"path/filepath"
	"testing"
)

func TestLifecycleAndFencing(t *testing.T) {
	d := t.TempDir()
	if e := os.Chmod(d, 0700); e != nil {
		t.Fatal(e)
	}
	s, e := Open(d, "pod/eth0")
	if e != nil {
		t.Fatal(e)
	}
	rec := Record{1, "pod/eth0", 1, "active"}
	if e = s.Write(rec); e != nil {
		t.Fatal(e)
	}
	if _, e = Open(d, "pod/eth0"); !errors.Is(e, ErrBusy) {
		t.Fatalf("concurrent owner: %v", e)
	}
	bad := rec
	bad.Generation = 2
	if e = s.Write(bad); !errors.Is(e, ErrConflict) {
		t.Fatalf("premature generation: %v", e)
	}
	rec.Phase = "deleting"
	if e = s.Write(rec); e != nil {
		t.Fatal(e)
	}
	bad = rec
	bad.Phase = "active"
	if e = s.Write(bad); !errors.Is(e, ErrConflict) {
		t.Fatalf("resurrection: %v", e)
	}
	rec.Phase = "retired"
	if e = s.Write(rec); e != nil {
		t.Fatal(e)
	}
	rec.Generation++
	rec.Phase = "active"
	if e = s.Write(rec); e != nil {
		t.Fatal(e)
	}
	bad = rec
	bad.Generation--
	bad.Phase = "deleting"
	if e = s.Write(bad); !errors.Is(e, ErrConflict) {
		t.Fatalf("stale cleanup: %v", e)
	}
	got, e := s.Read()
	if e != nil || got != rec {
		t.Fatalf("read: %+v %v", got, e)
	}
	if e = s.Close(); e != nil {
		t.Fatal(e)
	}
	next, e := Open(d, "pod/eth0")
	if e != nil {
		t.Fatal(e)
	}
	next.Close()
}
func TestUnsafeFilesAndCorruption(t *testing.T) {
	d := t.TempDir()
	if e := os.Chmod(d, 0700); e != nil {
		t.Fatal(e)
	}
	s, e := Open(d, "x")
	if e != nil {
		t.Fatal(e)
	}
	defer s.Close()
	p := filepath.Join(d, s.key+".json")
	if e = os.WriteFile(p, []byte("bad"), 0600); e != nil {
		t.Fatal(e)
	}
	if _, e = s.Read(); e == nil {
		t.Fatal("accepted corrupt record")
	}
	if e = s.Write(Record{1, "x", 1, "active"}); e == nil {
		t.Fatal("overwrote corruption")
	}
	if e = os.Remove(p); e != nil {
		t.Fatal(e)
	}
	if e = os.Symlink("/dev/null", p); e != nil {
		t.Fatal(e)
	}
	if _, e = s.Read(); e == nil {
		t.Fatal("followed symlink")
	}
}
func TestRejectUnsafeDirectory(t *testing.T) {
	d := t.TempDir()
	if e := os.Chmod(d, 0755); e != nil {
		t.Fatal(e)
	}
	if _, e := Open(d, "x"); e == nil {
		t.Fatal("accepted accessible directory")
	}
}
