// Linux ABI probe; normalize PR_GET_NO_NEW_PRIVS to native probe values:
// 1 = enabled, 2 = disabled. Build with GOOS=linux GOARCH=amd64 CGO_ENABLED=0.
package main

import (
	"fmt"
	"os"
	"syscall"
)

func main() {
	const prGetNoNewPrivs = 39
	value, _, errno := syscall.Syscall6(syscall.SYS_PRCTL, prGetNoNewPrivs, 0, 0, 0, 0, 0)
	if errno != 0 {
		fmt.Fprintln(os.Stderr, "PR_GET_NO_NEW_PRIVS:", errno)
		os.Exit(1)
	}
	state := 2
	if value == 1 {
		state = 1
	} else if value != 0 {
		fmt.Fprintln(os.Stderr, "unexpected flag:", value)
		os.Exit(1)
	}
	fmt.Printf("uid=%d euid=%d nnp=%d\n", os.Getuid(), os.Geteuid(), state)
}
