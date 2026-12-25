//go:build freebsd

package main

import "github.com/spiffe/spire/pkg/common/bsdharden"

// No ptrace, ktrace or core dump of oidc-discovery-provider for any user but
// root, and no set-id privilege for what it execs (procctl(2); see bsdharden).
// The process holds the TLS key of the issuer's host name.
func init() {
	bsdharden.Init("oidc-discovery-provider")
}
