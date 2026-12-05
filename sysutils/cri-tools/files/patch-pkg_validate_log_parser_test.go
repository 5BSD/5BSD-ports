--- /dev/null
+++ pkg/validate/log_parser_test.go
@@ -0,0 +1,78 @@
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
+	"os"
+	"path/filepath"
+	"reflect"
+	"strings"
+	"testing"
+
+	"github.com/onsi/gomega"
+	runtimeapi "k8s.io/cri-api/pkg/apis/runtime/v1"
+)
+
+//nolint:paralleltest // parseLogLine uses Gomega's process-wide failure handler; keep this wrapper integration test serial.
+func TestCRILogLogicalLines(t *testing.T) {
+	const stamp = "2026-11-14T13:05:33.867416334Z "
+
+	tests := []struct {
+		name    string
+		records []string
+		want    []string
+		streams []streamType
+	}{
+		{"full", []string{"stderr F full line"}, []string{"full line\n"}, []streamType{stderrType}},
+		{"fragmented", []string{"stderr P alpha", "stderr P beta", "stderr F "}, []string{"alphabeta\n"}, []streamType{stderrType}},
+		{"interleaved", []string{"stdout P out", "stderr P err", "stdout F put", "stderr F or"}, []string{"output\n", "error\n"}, []streamType{stdoutType, stderrType}},
+		{"separate", []string{"stdout F one", "stdout F two"}, []string{"one\n", "two\n"}, []streamType{stdoutType, stdoutType}},
+		{"empty", []string{"stdout F "}, []string{"\n"}, []streamType{stdoutType}},
+		{"unfinished", []string{"stderr P tail"}, []string{"tail"}, []streamType{stderrType}},
+		{"metadata", []string{"stderr P:extra first", "stderr F:extra  second"}, []string{"first second\n"}, []streamType{stderrType}},
+	}
+	for _, tc := range tests {
+		t.Run(tc.name, func(t *testing.T) {
+			gomega.RegisterTestingT(t)
+
+			var input strings.Builder
+			for _, record := range tc.records {
+				input.WriteString(stamp + record + "\n")
+			}
+
+			dir := t.TempDir()
+			if err := os.WriteFile(filepath.Join(dir, "container.log"), []byte(input.String()), 0o600); err != nil {
+				t.Fatal(err)
+			}
+
+			got := parseLogLine(context.Background(), &runtimeapi.PodSandboxConfig{LogDirectory: dir}, "container.log")
+
+			lines := make([]string, 0, len(got))
+			streams := make([]streamType, 0, len(got))
+
+			for _, msg := range got {
+				lines = append(lines, msg.log)
+				streams = append(streams, msg.stream)
+			}
+
+			if !reflect.DeepEqual(lines, tc.want) || !reflect.DeepEqual(streams, tc.streams) {
+				t.Fatalf("lines=%q streams=%q; want lines=%q streams=%q", lines, streams, tc.want, tc.streams)
+			}
+		})
+	}
+}
