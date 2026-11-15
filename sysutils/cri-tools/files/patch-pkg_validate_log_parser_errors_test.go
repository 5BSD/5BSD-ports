--- /dev/null
+++ pkg/validate/log_parser_errors_test.go
@@ -0,0 +1,53 @@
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
+	"context"
+	"errors"
+	"io"
+	"strings"
+	"testing"
+)
+
+type brokenLogReader struct{}
+
+func (brokenLogReader) Read([]byte) (int, error) { return 0, io.ErrUnexpectedEOF }
+func TestCRILogRejectsMalformed(t *testing.T) {
+	t.Parallel()
+
+	for _, input := range []string{"bad", "2026-11-14T13:05:33Z stdout", "invalid stdout F text", "2026-11-14T13:05:33Z other F text", "2026-11-14T13:05:33Z stdout X text"} {
+		if _, err := readCRILog(context.Background(), strings.NewReader(input)); err == nil {
+			t.Errorf("accepted %q", input)
+		}
+	}
+}
+
+func TestCRILogReadErrors(t *testing.T) {
+	t.Parallel()
+
+	if _, err := readCRILog(context.Background(), brokenLogReader{}); !errors.Is(err, io.ErrUnexpectedEOF) {
+		t.Fatalf("read error=%v", err)
+	}
+
+	ctx, cancel := context.WithCancel(context.Background())
+	cancel()
+
+	if _, err := readCRILog(ctx, strings.NewReader("")); !errors.Is(err, context.Canceled) {
+		t.Fatalf("context error=%v", err)
+	}
+}
