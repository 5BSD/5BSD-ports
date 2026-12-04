package config

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// TestPortsSampleConfig checks the actual port template with CRI-O's parser.
func TestPortsSampleConfig(t *testing.T) {
	template := os.Getenv("CRIO_PORTS_SAMPLE")
	if template == "" {
		t.Skip("not a ports sample test")
	}
	data, err := os.ReadFile(template)
	if err != nil {
		t.Fatal(err)
	}
	prefix := filepath.Join(t.TempDir(), "alternate-prefix")
	if err := os.MkdirAll(filepath.Join(prefix, "bin"), 0755); err != nil {
		t.Fatal(err)
	}
	runtime := filepath.Join(prefix, "bin", "ocijail")
	if err := os.WriteFile(runtime, []byte("#!/bin/sh\nexit 0\n"), 0755); err != nil {
		t.Fatal(err)
	}
	file := filepath.Join(t.TempDir(), "crio.conf")
	if err := os.WriteFile(file, []byte(strings.ReplaceAll(string(data), "%%PREFIX%%", prefix)), 0600); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", "/sbin:/bin:/usr/sbin:/usr/bin")
	c, err := DefaultConfig()
	if err != nil {
		t.Fatal(err)
	}
	if err := c.UpdateFromFile(context.Background(), file); err != nil {
		t.Fatal(err)
	}
	if c.DefaultRuntime != "ocijail" || c.Conmon != prefix+"/bin/conmon" {
		t.Fatalf("runtime=%q conmon=%q", c.DefaultRuntime, c.Conmon)
	}
	if c.NetworkDir != prefix+"/etc/cni/net.d/" || len(c.PluginDirs) != 1 || c.PluginDirs[0] != prefix+"/libexec/cni/" {
		t.Fatalf("network=%q plugins=%v", c.NetworkDir, c.PluginDirs)
	}
	if c.Runtimes["ocijail"] == nil || c.Runtimes["ocijail"].RuntimePath != runtime {
		t.Fatalf("ocijail runtime path not set to %q", runtime)
	}
	if err := c.Validate(false); err != nil {
		t.Fatalf("static validation: %v", err)
	}
	if err := c.RuntimeConfig.ValidateRuntimes(); err != nil {
		t.Fatalf("runtime validation: %v", err)
	}
	linux := c.Runtimes["linux-jail"]
	if linux == nil || linux.RuntimePath != runtime || linux.RuntimeType != "oci" {
		t.Fatalf("linux-jail handler was rejected or changed: %+v", linux)
	}
	osName, receipt, err := c.RequiredImagePolicy("linux-jail")
	if err != nil || osName != "linux" || receipt == "" {
		t.Fatalf("linux policy = %q, %q, %v", osName, receipt, err)
	}
	osName, receipt, err = c.RequiredImagePolicy("")
	if err != nil || osName != "" || receipt != "" {
		t.Fatalf("default policy = %q, %q, %v", osName, receipt, err)
	}
	if _, _, err = c.RequiredImagePolicy("missing-handler"); err == nil {
		t.Fatal("unknown runtime handler accepted")
	}
}
