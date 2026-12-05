--- /dev/null
+++ plugins/ipam/host-local/backend/disk/match_lease.go
@@ -0,0 +1,135 @@
+package disk
+
+import (
+	"bufio"
+	"io"
+	"strings"
+	"unicode"
+	"unicode/utf8"
+)
+
+type leaseMatchState struct {
+	expected string
+	at       int
+	bad      bool
+}
+
+// matchLeaseFile implements exactly strings.TrimSpace(contents)==expected,
+// with memory bounded independently of the on-disk file size. It consumes
+// the whole file so later I/O errors remain visible to the scan.
+func matchLeaseFile(path string, expected []string) ([]bool, error) {
+	f, e := openLeaseFile(path)
+	if e != nil {
+		return nil, e
+	}
+	defer f.Close()
+	return matchLeaseReader(f, expected)
+}
+
+func matchLeaseReader(input io.Reader, expected []string) ([]bool, error) {
+	states := make([]leaseMatchState, len(expected))
+	for i, v := range expected {
+		states[i] = leaseMatchState{expected: v, bad: strings.TrimSpace(v) != v}
+	}
+	r := bufio.NewReader(input)
+	started := false
+	for {
+		// Fast-path a buffered run of printable ASCII. None of these bytes can
+		// be trimmed or begin a multi-byte rune; matching the complete run at
+		// once preserves the per-rune state machine without per-byte overhead.
+		if started && r.Buffered() > 0 {
+			chunk, err := r.Peek(r.Buffered())
+			if err != nil {
+				return nil, err
+			}
+			n := 0
+			for n < len(chunk) && chunk[n] >= 0x21 && chunk[n] <= 0x7e {
+				n++
+			}
+			if n > 1 {
+				live := 0
+				for i := range states {
+					state := &states[i]
+					if state.bad {
+						continue
+					}
+					if n > len(state.expected)-state.at || state.expected[state.at:state.at+n] != string(chunk[:n]) {
+						state.bad = true
+						continue
+					}
+					state.at += n
+					live++
+				}
+				if _, err = r.Discard(n); err != nil {
+					return nil, err
+				}
+				if live == 0 {
+					if _, err := io.Copy(io.Discard, r); err != nil {
+						return nil, err
+					}
+					break
+				}
+				continue
+			}
+		}
+		ch, size, err := r.ReadRune()
+		if err == io.EOF {
+			break
+		}
+		if err != nil {
+			return nil, err
+		}
+		var raw string
+		if ch == utf8.RuneError && size == 1 {
+			if err = r.UnreadRune(); err != nil {
+				return nil, err
+			}
+			b, err := r.ReadByte()
+			if err != nil {
+				return nil, err
+			}
+			raw = string([]byte{b})
+		} else {
+			raw = string(ch)
+		}
+		space := unicode.IsSpace(ch)
+		if !started && space {
+			continue
+		}
+		started = true
+		live := 0
+		for i := range states {
+			s := &states[i]
+			if s.bad {
+				continue
+			}
+			if s.at == len(s.expected) {
+				if !space {
+					s.bad = true
+				}
+				continue
+			}
+			if !strings.HasPrefix(s.expected[s.at:], raw) {
+				s.bad = true
+				continue
+			}
+			s.at += len(raw)
+		}
+		for i := range states {
+			if !states[i].bad {
+				live++
+			}
+		}
+		if live == 0 {
+			if _, err := io.Copy(io.Discard, r); err != nil {
+				return nil, err
+			}
+			break
+		}
+	}
+	result := make([]bool, len(states))
+	for i, s := range states {
+		result[i] = !s.bad && s.at == len(s.expected)
+	}
+	return result, nil
+}
