//go:build !freebsd

package catalog

import (
	"github.com/spiffe/spire/pkg/agent/plugin/nodeattestor/tpmdevid"
	"github.com/spiffe/spire/pkg/common/catalog"
)

func platformNodeAttestors() []catalog.BuiltIn {
	return []catalog.BuiltIn{tpmdevid.BuiltIn()}
}
