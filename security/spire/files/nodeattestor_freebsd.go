//go:build freebsd

package catalog

import "github.com/spiffe/spire/pkg/common/catalog"

// The TPM dependency does not currently compile on FreeBSD. Omit this
// attestor until a native implementation can be built and validated.
func platformNodeAttestors() []catalog.BuiltIn { return nil }
