//go:build freebsd

package main

import "github.com/spiffe/spire/pkg/common/bsdharden"

// No ptrace, ktrace or core dump of spire-server for any user but root, and no
// set-id privilege for what it execs (procctl(2); see bsdharden).
func init() {
	bsdharden.Init("spire-server")
}
