//go:build !windows && !freebsd

package peertracker

import "net"

var listenUnix = net.ListenUnix
