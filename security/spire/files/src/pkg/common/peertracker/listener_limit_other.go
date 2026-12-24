//go:build !freebsd

package peertracker

import "net"

func limitListener(*net.UnixListener) error { return nil }

func limitAcceptedConn(net.Conn) error { return nil }
