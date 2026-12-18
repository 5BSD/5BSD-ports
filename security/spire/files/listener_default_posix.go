//go:build !freebsd && !windows

package peertracker

import "net"

func defaultUnixListener(network string, addr *net.UnixAddr) (*net.UnixListener, error) {
	return net.ListenUnix(network, addr)
}
