--- pkg/validate/container.go
+++ pkg/validate/container.go
@@ -17,12 +17,10 @@
 package validate
 
 import (
-	"bufio"
 	"context"
 	"errors"
 	"os"
 	"path/filepath"
-	"regexp"
 	"strings"
 	"time"
 
@@ -689,30 +687,6 @@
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
@@ -722,23 +696,8 @@
 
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
 
@@ -762,25 +721,6 @@
 	}
 
 	Expect(found).To(BeTrue(), "expected log %q (stream=%q) not found in logs %+v", log, stream, msgs)
-}
-
-// verifyLogContentsRe verifies the contents of container log using the provided regular expression pattern.
-func verifyLogContentsRe(ctx context.Context, podConfig *runtimeapi.PodSandboxConfig, logPath, pattern string, stream streamType) {
-	By("verify log contents using regex pattern")
-
-	msgs := parseLogLine(ctx, podConfig, logPath)
-
-	found := false
-
-	for _, msg := range msgs {
-		if matched, _ := regexp.MatchString(pattern, msg.log); matched && msg.stream == stream {
-			found = true
-
-			break
-		}
-	}
-
-	Expect(found).To(BeTrue(), "expected log pattern %q (stream=%q) to match logs %+v", pattern, stream, msgs)
 }
 
 // listContainerStatsForID lists container for containerID.
