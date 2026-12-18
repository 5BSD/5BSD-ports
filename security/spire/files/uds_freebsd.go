//go:build freebsd

package peertracker

import "errors"

// FreeBSD LOCAL_CREDS has the numeric value used for LOCAL_PEERPID on
// other BSDs. It is a boolean socket option, not a process identifier.
// Refuse caller identification until a race-safe implementation is present.
func getCallerInfoFromFileDescriptor(fd uintptr) (CallerInfo, error) {
	return CallerInfo{}, errors.New("peer process identification is not supported on FreeBSD")
}
