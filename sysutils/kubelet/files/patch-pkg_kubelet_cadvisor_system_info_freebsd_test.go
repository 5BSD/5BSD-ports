--- pkg/kubelet/cadvisor/system_info_freebsd_test.go.orig
+++ pkg/kubelet/cadvisor/system_info_freebsd_test.go
@@ -0,0 +1,119 @@
+//go:build freebsd
+
+// Copyright 2026 The Kubernetes Authors.
+// SPDX-License-Identifier: Apache-2.0
+
+package cadvisor
+
+import (
+	"errors"
+	"os"
+	"testing"
+)
+
+func TestFreeBSDBootIDStableAcrossReaders(t *testing.T) {
+	data := []byte{0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15}
+	read := func(name string) ([]byte, error) {
+		if name != "kern.boot_id" {
+			t.Fatalf("unexpected sysctl %q", name)
+		}
+		return append([]byte(nil), data...), nil
+	}
+	for i := 0; i < 2; i++ {
+		got, err := freeBSDBootID(read)
+		if err != nil || got != "00010203-0405-0607-0809-0a0b0c0d0e0f" {
+			t.Fatalf("%q %v", got, err)
+		}
+	}
+	data[15]++
+	got, err := freeBSDBootID(read)
+	if err != nil || got != "00010203-0405-0607-0809-0a0b0c0d0e10" {
+		t.Fatalf("changed boot: %q %v", got, err)
+	}
+}
+
+func TestFreeBSDBootIDRejectsInvalidData(t *testing.T) {
+	for _, size := range []int{0, 15, 17} {
+		got, err := freeBSDBootID(func(string) ([]byte, error) { return make([]byte, size), nil })
+		if err == nil || got != "" {
+			t.Fatalf("size %d: %q %v", size, got, err)
+		}
+	}
+	failure := errors.New("sysctl unavailable")
+	got, err := freeBSDBootID(func(string) ([]byte, error) { return nil, failure })
+	if got != "" || !errors.Is(err, failure) {
+		t.Fatalf("%q %v", got, err)
+	}
+}
+
+func TestOSReleasePrettyName(t *testing.T) {
+	for _, tc := range []struct{ input, want string }{
+		{"NAME=5BSD\nPRETTY_NAME=\"5BSD 16.0-CURRENT\"\n", "5BSD 16.0-CURRENT"},
+		{"PRETTY_NAME='FreeBSD 16'", "FreeBSD 16"},
+		{"PRETTY_NAME=FreeBSD", "FreeBSD"},
+		{`PRETTY_NAME="5BSD \"test\" \\ \$HOME"`, `5BSD "test" \ $HOME`},
+		{`PRETTY_NAME="5BSD $(touch /tmp/not-executed)"`, `5BSD $(touch /tmp/not-executed)`},
+		{"# PRETTY_NAME=bad\nOTHER_PRETTY_NAME=bad\nPRETTY_NAME=good", "good"},
+		{"PRETTY_NAME=first\nPRETTY_NAME=second", "second"},
+		{"PRETTY_NAME=\"unfinished", ""},
+		{"PRETTY_NAME=unquoted space", ""},
+		{"PRETTY_NAME='bad'quote'", ""},
+		{"PRETTY_NAME=bad\x00value", ""},
+	} {
+		if got := osReleasePrettyName(tc.input); got != tc.want {
+			t.Errorf("%q: got %q want %q", tc.input, got, tc.want)
+		}
+	}
+}
+
+func TestFreeBSDVersionPrefersInstalledOSMetadata(t *testing.T) {
+	var reads []string
+	kernel := func(name string) (string, error) {
+		if name != "kern.osrelease" {
+			t.Fatalf("unexpected sysctl %q", name)
+		}
+		return "16.0-CURRENT\n", nil
+	}
+	read := func(path string) ([]byte, error) {
+		reads = append(reads, path)
+		return []byte("PRETTY_NAME=\"5BSD 16.0-CURRENT\"\n"), nil
+	}
+	release, image, err := freeBSDVersion(kernel, read)
+	if err != nil || release != "16.0-CURRENT" || image != "5BSD 16.0-CURRENT" || len(reads) != 1 || reads[0] != "/etc/os-release" {
+		t.Fatalf("%q %q %v %v", release, image, err, reads)
+	}
+}
+
+func TestFreeBSDVersionFallbacks(t *testing.T) {
+	kernel := func(string) (string, error) { return "16.0-CURRENT", nil }
+	read := func(path string) ([]byte, error) {
+		if path == "/etc/os-release" {
+			return nil, os.ErrNotExist
+		}
+		return []byte("PRETTY_NAME='5BSD fallback'"), nil
+	}
+	_, image, err := freeBSDVersion(kernel, read)
+	if err != nil || image != "5BSD fallback" {
+		t.Fatalf("%q %v", image, err)
+	}
+	_, image, err = freeBSDVersion(kernel, func(string) ([]byte, error) { return []byte("PRETTY_NAME=\"bad"), nil })
+	if err != nil || image != "FreeBSD 16.0-CURRENT" {
+		t.Fatalf("%q %v", image, err)
+	}
+}
+
+func TestFreeBSDVersionRejectsUnknownKernel(t *testing.T) {
+	read := func(string) ([]byte, error) {
+		t.Fatal("should not read metadata after sysctl failure")
+		return nil, nil
+	}
+	for _, kernel := range []func(string) (string, error){
+		func(string) (string, error) { return "", errors.New("unavailable") },
+		func(string) (string, error) { return " \n", nil },
+	} {
+		release, image, err := freeBSDVersion(kernel, read)
+		if err == nil || release != "" || image != "" {
+			t.Fatalf("%q %q %v", release, image, err)
+		}
+	}
+}
