package main

import (
	"fmt"
	"os"
	"path/filepath"
	"syscall"
)

func main() {
	d, e := os.MkdirTemp("", "go-kernel-probe-")
	if e != nil {
		panic(e)
	}
	defer os.RemoveAll(d)
	p := filepath.Join(d, "fifo")
	if e = syscall.Mknod(p, syscall.S_IFIFO|0600, 0); e != nil {
		panic(e)
	}
	s, e := os.Stat(p)
	if e != nil {
		panic(e)
	}
	if s.Mode()&os.ModeNamedPipe == 0 {
		panic("not a named pipe")
	}
	entries, e := os.ReadDir(d)
	if e != nil || len(entries) != 1 {
		panic(fmt.Sprintf("readdir: %v %d", e, len(entries)))
	}
	fmt.Println("Go bootstrap filesystem ABI probe: PASS")
}
