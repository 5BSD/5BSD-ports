//go:build !freebsd

package peertracker

import (
	"errors"
	"net"
)

// errListenerNoDescriptor is never returned here; listener_posix.go names it.
var errListenerNoDescriptor = errors.New("listener has no descriptor")

func limitListener(*net.UnixListener) error { return nil }

func limitAcceptedConn(net.Conn) error { return nil }
