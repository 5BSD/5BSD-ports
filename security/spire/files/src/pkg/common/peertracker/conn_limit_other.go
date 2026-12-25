//go:build !freebsd

package peertracker

import "net"

func limitUDSConn(net.Conn) error { return nil }
