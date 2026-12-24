--- pkg/common/peertracker/tracker_bsd.go.orig	1979-11-30 00:00:00 UTC
+++ pkg/common/peertracker/tracker_bsd.go
@@ -88,7 +88,15 @@ func (b *bsdTracker) NewWatcher(info CallerInfo) (Watc
 	}
 	log := b.log.WithField(telemetry.PID, pid)
 
-	return newBSDWatcher(info, done, log), nil
+	// Snapshot what identifies the process now holding the PID, so that
+	// IsAlive can tell a reused PID apart (as the Linux tracker does with
+	// the starttime and owner it reads from /proc).
+	check, err := newCallerCheck(info)
+	if err != nil {
+		return nil, fmt.Errorf("could not resolve caller information: %w", err)
+	}
+
+	return newBSDWatcher(info, done, check, log), nil
 }
 
 func (b *bsdTracker) addKeventForWatcher(pid int) error {
@@ -162,17 +170,19 @@ type bsdWatcher struct {
 
 type bsdWatcher struct {
 	closed bool
+	check  callerCheck
 	done   <-chan struct{}
 	mtx    sync.Mutex
 	pid    int32
 	log    logrus.FieldLogger
 }
 
-func newBSDWatcher(info CallerInfo, done <-chan struct{}, log logrus.FieldLogger) *bsdWatcher {
+func newBSDWatcher(info CallerInfo, done <-chan struct{}, check callerCheck, log logrus.FieldLogger) *bsdWatcher {
 	return &bsdWatcher{
-		done: done,
-		pid:  info.PID,
-		log:  log,
+		done:  done,
+		check: check,
+		pid:   info.PID,
+		log:   log,
 	}
 }
 
@@ -214,8 +224,14 @@ func (b *bsdWatcher) IsAlive() error {
 		b.log.Warn("Caller exit detected via kevent notification")
 		return errors.New("caller exit detected via kevent notification")
 	default:
-		return nil
 	}
+
+	if err := b.check(); err != nil {
+		b.log.WithError(err).Warn("New process detected: process does not match original caller")
+		return fmt.Errorf("new process detected: %w", err)
+	}
+
+	return nil
 }
 
 func (b *bsdWatcher) PID() int32 {
