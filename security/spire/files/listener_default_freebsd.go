//go:build freebsd

package peertracker

import (
	"context"
	"net"
	"syscall"

	"golang.org/x/sys/unix"
)

// Candidate 5BSD ABI. If unavailable, do not expose a peer-tracked listener.
// The option must be set before bind/listen so every accepted connection is
// bound from the moment it is established.
const localBindPeerToken = 9

func defaultUnixListener(network string, addr *net.UnixAddr) (*net.UnixListener, error) {
	return listenUnixWithBinding(network, addr, func(fd int) error {
		return unix.SetsockoptInt(fd, 0, localBindPeerToken, 1)
	})
}

func listenUnixWithBinding(network string, addr *net.UnixAddr, bind func(int) error) (*net.UnixListener, error) {
	config := net.ListenConfig{Control: func(_, _ string, raw syscall.RawConn) error {
		var bindErr error
		if err := raw.Control(func(fd uintptr) { bindErr = bind(int(fd)) }); err != nil {
			return err
		}
		return bindErr
	}}
	listener, err := config.Listen(context.Background(), network, addr.String())
	if err != nil {
		return nil, err
	}
	unixListener, ok := listener.(*net.UnixListener)
	if !ok {
		listener.Close()
		return nil, ErrUnsupportedTransport
	}
	return unixListener, nil
}
