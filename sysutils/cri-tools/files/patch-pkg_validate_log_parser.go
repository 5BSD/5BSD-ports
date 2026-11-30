--- /dev/null
+++ pkg/validate/log_parser.go
@@ -0,0 +1,88 @@
+/*
+Copyright 2017 The Kubernetes Authors.
+
+Licensed under the Apache License, Version 2.0 (the "License");
+you may not use this file except in compliance with the License.
+You may obtain a copy of the License at
+
+    http://www.apache.org/licenses/LICENSE-2.0
+
+Unless required by applicable law or agreed to in writing, software
+distributed under the License is distributed on an "AS IS" BASIS,
+WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
+See the License for the specific language governing permissions and
+limitations under the License.
+*/
+
+package validate
+
+import (
+	"bufio"
+	"context"
+	"errors"
+	"fmt"
+	"io"
+	"strings"
+	"time"
+)
+
+// readCRILog reconstructs logical lines independently for each stream. Partial
+// records do not contain an application newline. Keep unfinished lines at EOF
+// so callers inspecting a running container can still observe its output.
+func readCRILog(ctx context.Context, input io.Reader) ([]logMessage, error) {
+	var messages []logMessage
+
+	pending := make(map[streamType]int)
+
+	scanner := bufio.NewScanner(input)
+	for scanner.Scan() {
+		if err := ctx.Err(); err != nil {
+			return nil, err
+		}
+
+		fields := strings.SplitN(scanner.Text(), " ", 4)
+		if len(fields) != 4 {
+			return nil, errors.New("invalid CRI log: expected four fields")
+		}
+
+		timestamp, err := time.Parse(time.RFC3339Nano, fields[0])
+		if err != nil {
+			return nil, fmt.Errorf("invalid CRI timestamp: %w", err)
+		}
+
+		stream := streamType(fields[1])
+		if stream != stdoutType && stream != stderrType {
+			return nil, fmt.Errorf("invalid CRI stream %q", fields[1])
+		}
+		// CRI permits colon-separated metadata following the primary tag.
+		tag, _, _ := strings.Cut(fields[2], ":")
+		if tag != "P" && tag != "F" {
+			return nil, fmt.Errorf("invalid CRI log tag %q", fields[2])
+		}
+
+		index, found := pending[stream]
+		if !found {
+			index = len(messages)
+			messages = append(messages, logMessage{timestamp: timestamp, stream: stream})
+		}
+
+		messages[index].log += fields[3]
+		if tag == "P" {
+			pending[stream] = index
+		} else {
+			messages[index].log += "\n"
+
+			delete(pending, stream)
+		}
+	}
+
+	if err := scanner.Err(); err != nil {
+		return nil, err
+	}
+
+	if err := ctx.Err(); err != nil {
+		return nil, err
+	}
+
+	return messages, nil
+}
