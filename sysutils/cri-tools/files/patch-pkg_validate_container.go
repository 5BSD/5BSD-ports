--- pkg/validate/container.go
+++ pkg/validate/container.go
@@ -17,7 +17,6 @@
 package validate
 
 import (
-	"bufio"
 	"context"
 	"errors"
 	"os"
@@ -689,30 +688,6 @@
 	return false
 }
 
-// parseCRILog parses logs in CRI log format.
-// CRI log format example :
-//
-//	2016-10-06T00:17:09.669794202Z stdout P The content of the log entry 1
-//	2016-10-06T00:17:10.113242941Z stderr F The content of the log entry 2
-func parseCRILog(log string, msg *logMessage) {
-	logMessage := strings.SplitN(log, " ", 4)
-
-	if len(log) < 4 {
-		err := errors.New("invalid CRI log")
-		framework.ExpectNoError(err, "failed to parse CRI log: %v", err)
-	}
-
-	timeStamp, err := time.Parse(time.RFC3339Nano, logMessage[0])
-	framework.ExpectNoError(err, "failed to parse timeStamp: %v", err)
-
-	stream := logMessage[1]
-
-	msg.timestamp = timeStamp
-	msg.stream = streamType(stream)
-	// Skip the tag field.
-	msg.log = logMessage[3] + "\n"
-}
-
 // parseLogLine parses log by row.
 func parseLogLine(ctx context.Context, podConfig *runtimeapi.PodSandboxConfig, logPath string) []logMessage {
 	path := filepath.Join(podConfig.GetLogDirectory(), logPath)
@@ -722,23 +697,8 @@
 
 	defer f.Close()
 
-	var msg logMessage
-
-	var msgLog []logMessage
-
-	scanner := bufio.NewScanner(f)
-	for scanner.Scan() {
-		if err := ctx.Err(); err != nil {
-			break
-		}
-
-		parseCRILog(scanner.Text(), &msg)
-		msgLog = append(msgLog, msg)
-	}
-
-	if err := scanner.Err(); err != nil {
-		framework.ExpectNoError(err, "failed to read log by row: %v", err)
-	}
+	msgLog, err := readCRILog(ctx, f)
+	framework.ExpectNoError(err, "failed to parse container log: %v", err)
 
 	framework.Logf("Parse container log succeed")
 
