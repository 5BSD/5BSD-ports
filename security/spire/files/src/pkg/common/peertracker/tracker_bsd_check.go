//go:build darwin || netbsd || openbsd

package peertracker

// callerCheck reports an error if the process holding the watched PID is no
// longer the one that made the connection.
type callerCheck func() error

// These platforms rely on kqueue exit notification alone, as before.
func newCallerCheck(CallerInfo) (callerCheck, error) {
	return func() error { return nil }, nil
}
