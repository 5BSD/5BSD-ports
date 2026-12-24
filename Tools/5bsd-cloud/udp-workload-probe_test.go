package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"net"
	"strings"
	"testing"
	"time"
)

type readEvent struct {
	tag  string
	peer *net.UDPAddr
	err  error
	old  bool
}
type fakePacket struct {
	local       *net.UDPAddr
	destination *net.UDPAddr
	events      []readEvent
	sent        []string
	deadlineErr error
	writeErr    error
}

func (f *fakePacket) LocalAddr() net.Addr { return f.local }
func (f *fakePacket) WriteToUDP(data []byte, d *net.UDPAddr) (int, error) {
	f.destination = d
	f.sent = append(f.sent, string(data))
	return len(data), f.writeErr
}
func (f *fakePacket) SetReadDeadline(time.Time) error  { return f.deadlineErr }
func (f *fakePacket) SetWriteDeadline(time.Time) error { return f.deadlineErr }
func (f *fakePacket) ReadFromUDP(data []byte) (int, *net.UDPAddr, error) {
	if len(f.events) == 0 {
		return 0, nil, errors.New("unexpected extra receive")
	}
	event := f.events[0]
	f.events = f.events[1:]
	payload := event.tag + " " + f.sent[len(f.sent)-1]
	if event.old {
		payload = "A old-token"
	}
	peer := event.peer
	if peer == nil {
		peer = f.destination
	}
	return copy(data, payload), peer, event.err
}

type timeoutError struct{}

func (timeoutError) Error() string   { return "deadline" }
func (timeoutError) Timeout() bool   { return true }
func (timeoutError) Temporary() bool { return true }
func fake() (*fakePacket, *net.UDPAddr) {
	return &fakePacket{local: &net.UDPAddr{IP: net.ParseIP("10.244.1.5"), Port: 41001}}, &net.UDPAddr{IP: net.ParseIP("10.96.0.20"), Port: 5353}
}
func TestUDPReplyAndSourceTuple(t *testing.T) {
	f, d := fake()
	f.events = []readEvent{{tag: "A"}}
	result := observe(f, d, request{Phase: "initial", Expect: "reply", Tag: "A"}, time.Second, strings.Repeat("a", 32))
	if result["result"] != "PASS" || result["observed"] != "reply" {
		t.Fatal(result)
	}
	source := result["source"].([]any)
	if source[0] != "10.244.1.5" || source[1] != 41001 {
		t.Fatal(source)
	}
}
func TestWrongPeerCurrentTokenFailsBothExpectations(t *testing.T) {
	for _, expect := range []string{"reply", "timeout"} {
		f, d := fake()
		f.events = []readEvent{{tag: "A", peer: &net.UDPAddr{IP: net.ParseIP("10.244.1.9"), Port: 5353}}}
		result := observe(f, d, request{Phase: "wrong-peer", Expect: expect, Tag: "A"}, time.Second, "token")
		if result["result"] != "FAIL" || result["observed"] != "unexpected_reply" || result["payload_hex"] == nil || result["peer"] == nil {
			t.Fatal(result)
		}
	}
}
func TestOldTokenIgnored(t *testing.T) {
	f, d := fake()
	f.events = []readEvent{{old: true, peer: &net.UDPAddr{IP: net.ParseIP("10.244.1.9"), Port: 5353}}, {tag: "B"}}
	result := observe(f, d, request{Phase: "new", Expect: "reply", Tag: "B"}, time.Second, "token")
	if result["result"] != "PASS" || len(result["ignored_datagrams"].([]map[string]any)) != 1 {
		t.Fatal(result)
	}
}
func TestUnexpectedLimitStructured(t *testing.T) {
	f, d := fake()
	for range 32 {
		f.events = append(f.events, readEvent{old: true})
	}
	result := observe(f, d, request{Phase: "flood", Expect: "timeout"}, time.Second, "token")
	if result["observed"] != "unexpected_datagrams" || result["result"] != "FAIL" {
		t.Fatal(result)
	}
	if len(result["ignored_datagrams"].([]map[string]any)) != 32 {
		t.Fatal(result)
	}
}
func TestTimeoutAndSocketErrors(t *testing.T) {
	for _, tc := range []struct {
		err               error
		observed, verdict string
	}{{timeoutError{}, "timeout", "PASS"}, {errors.New("unreachable"), "socket_error", "FAIL"}} {
		f, d := fake()
		f.events = []readEvent{{err: tc.err}}
		result := observe(f, d, request{Phase: "empty", Expect: "timeout"}, time.Second, "token")
		if result["observed"] != tc.observed || result["result"] != tc.verdict {
			t.Fatal(result)
		}
	}
}
func TestUDPWriteAndDeadlineErrors(t *testing.T) {
	for _, where := range []string{"write", "deadline"} {
		f, d := fake()
		if where == "write" {
			f.writeErr = errors.New("write")
		} else {
			f.deadlineErr = errors.New("deadline")
		}
		result := observe(f, d, request{Phase: "error", Expect: "timeout"}, time.Second, "token")
		if result["observed"] != "socket_error" || result["result"] != "FAIL" {
			t.Fatal(result)
		}
	}
}
func TestPersistentJSONSequence(t *testing.T) {
	f, d := fake()
	f.events = []readEvent{{tag: "A"}, {err: timeoutError{}}, {tag: "B"}}
	input := `{"phase":"A","expect":"reply","tag":"A"}` + "\n" + `{"phase":"empty","expect":"timeout"}` + "\n" + `{"phase":"B","expect":"reply","tag":"B"}` + "\n"
	var output bytes.Buffer
	counter := 0
	code := runClient(f, d, time.Second, strings.NewReader(input), &output, func() (string, error) { counter++; return strings.Repeat(string(rune('a'+counter)), 32), nil })
	if code != 0 || len(f.sent) != 3 || f.sent[0] == f.sent[1] {
		t.Fatalf("code=%d output=%s", code, output.String())
	}
	decoder := json.NewDecoder(&output)
	var summary map[string]any
	for i := 0; i < 4; i++ {
		var record map[string]any
		if err := decoder.Decode(&record); err != nil {
			t.Fatal(err)
		}
		summary = record
	}
	if summary["event"] != "summary" || summary["probes"] != float64(3) || summary["result"] != "PASS" {
		t.Fatal(summary)
	}
}
func TestFailedProbeContinuesAndSummaryFails(t *testing.T) {
	f, d := fake()
	f.events = []readEvent{{tag: "A"}, {tag: "B"}}
	input := `{"phase":"wrong","expect":"reply","tag":"B"}` + "\n" + `{"phase":"next","expect":"reply","tag":"B"}` + "\n"
	var output bytes.Buffer
	if code := runClient(f, d, time.Second, strings.NewReader(input), &output, func() (string, error) { return "token", nil }); code != 1 {
		t.Fatal(code)
	}
	if !strings.Contains(output.String(), `"failures":1`) || len(f.sent) != 2 {
		t.Fatal(output.String())
	}
}
func TestInputAndEmptyCannotPass(t *testing.T) {
	for _, input := range []string{"", `{"phase":"bad","expect":"reply"}`, `{"phase":"bad","expect":"timeout"} {}`, strings.Repeat("x", 65537)} {
		f, d := fake()
		var output bytes.Buffer
		if code := runClient(f, d, time.Second, strings.NewReader(input), &output, func() (string, error) { return "token", nil }); code == 0 {
			t.Fatal("invalid input passed", input)
		}
		if len(f.sent) != 0 {
			t.Fatal("invalid input sent traffic")
		}
	}
}
func TestTokenFailureNoTraffic(t *testing.T) {
	f, d := fake()
	var output bytes.Buffer
	code := runClient(f, d, time.Second, strings.NewReader(`{"phase":"x","expect":"timeout"}`), &output, func() (string, error) { return "", io.ErrUnexpectedEOF })
	if code != 2 || len(f.sent) != 0 || !strings.Contains(output.String(), "token_error") {
		t.Fatal(code, output.String())
	}
}
func TestAddressAndRequestValidation(t *testing.T) {
	for _, value := range []string{"example.com", "::1", "not-an-address"} {
		if _, err := ipv4(value, 5353); err == nil {
			t.Fatal(value)
		}
	}
	for _, port := range []int{0, 65536} {
		if _, err := ipv4("127.0.0.1", port); err == nil {
			t.Fatal(port)
		}
	}
	if validateRequest(request{Phase: "x", Expect: "reply", Tag: "A"}) != nil {
		t.Fatal("valid request rejected")
	}
	if validateRequest(request{Phase: "x", Expect: "other"}) == nil {
		t.Fatal("bad expectation accepted")
	}
}

type memoryConn struct {
	input    *bytes.Reader
	output   bytes.Buffer
	closed   bool
	deadline bool
}

func (c *memoryConn) Read(b []byte) (int, error)       { return c.input.Read(b) }
func (c *memoryConn) Write(b []byte) (int, error)      { return c.output.Write(b) }
func (c *memoryConn) Close() error                     { c.closed = true; return nil }
func (c *memoryConn) LocalAddr() net.Addr              { return &net.TCPAddr{} }
func (c *memoryConn) RemoteAddr() net.Addr             { return &net.TCPAddr{} }
func (c *memoryConn) SetDeadline(time.Time) error      { c.deadline = true; return nil }
func (c *memoryConn) SetReadDeadline(time.Time) error  { return nil }
func (c *memoryConn) SetWriteDeadline(time.Time) error { return nil }
func TestTCPEchoExactAndBounded(t *testing.T) {
	for _, size := range []int{32, 70000} {
		input := bytes.Repeat([]byte("a"), size)
		c := &memoryConn{input: bytes.NewReader(input)}
		echoTCP(c, "A")
		expected := size
		if expected > 65536 {
			expected = 65536
		}
		if c.output.Len() != expected+2 || !bytes.Equal(c.output.Bytes(), append([]byte("A "), input[:expected]...)) || !c.closed || !c.deadline {
			t.Fatal("echo/closure/deadline mismatch")
		}
	}
}

// No sockets: feed deterministic echo bytes through a single net.Conn stub.
type persistentTCPConn struct {
	memoryConn
	writes    int
	deadlines []time.Time
}

func (c *persistentTCPConn) LocalAddr() net.Addr {
	return &net.TCPAddr{IP: net.ParseIP("10.244.1.3"), Port: 41200}
}
func (c *persistentTCPConn) RemoteAddr() net.Addr {
	return &net.TCPAddr{IP: net.ParseIP("10.96.1.9"), Port: 5353}
}
func (c *persistentTCPConn) Write(b []byte) (int, error) { c.writes++; return c.memoryConn.Write(b) }
func (c *persistentTCPConn) SetDeadline(d time.Time) error {
	c.deadlines = append(c.deadlines, d)
	return nil
}
func TestPersistentTCPUsesOneConnectionAndMonotonicSequence(t *testing.T) {
	a, b := strings.Repeat("a", 32), strings.Repeat("b", 32)
	c := &persistentTCPConn{memoryConn: memoryConn{input: bytes.NewReader([]byte("A " + a + b))}}
	values := []string{strings.Repeat("c", 32), a, b}
	index := 0
	tokens := func() (string, error) { v := values[index]; index++; return v, nil }
	var output bytes.Buffer
	code := runTCPClient(c, &net.UDPAddr{IP: net.ParseIP("10.96.1.9"), Port: 5353}, time.Second, strings.NewReader("{\"phase\":\"one\",\"expect\":\"reply\",\"tag\":\"A\"}\n{\"phase\":\"two\",\"expect\":\"reply\",\"tag\":\"A\"}\n"), &output, tokens)
	if code != 0 || c.writes != 2 || !c.closed || len(c.deadlines) != 2 {
		t.Fatal("single-connection lifecycle", code, c.writes, c.closed)
	}
	decoder := json.NewDecoder(&output)
	for i := 1; i <= 2; i++ {
		var r map[string]any
		if decoder.Decode(&r) != nil || r["sequence"] != float64(i) || r["connections"] != float64(1) || r["connection_id"] != values[0] || r["result"] != "PASS" {
			t.Fatal(r)
		}
	}
	var summary map[string]any
	if decoder.Decode(&summary) != nil || summary["event"] != "summary" || summary["probes"] != float64(2) || summary["connections"] != float64(1) {
		t.Fatal(summary)
	}
}
func TestPersistentTCPBrokenStreamStopsWithoutReconnect(t *testing.T) {
	c := &persistentTCPConn{memoryConn: memoryConn{input: bytes.NewReader([]byte("A truncated"))}}
	var output bytes.Buffer
	command := "{\"phase\":\"one\",\"expect\":\"reply\",\"tag\":\"A\"}\n"
	code := runTCPClient(c, &net.UDPAddr{IP: net.ParseIP("10.96.1.9"), Port: 5353}, time.Second, strings.NewReader(command+command), &output, func() (string, error) { return strings.Repeat("a", 32), nil })
	if code != 1 || c.writes != 1 || !c.closed {
		t.Fatal("broken stream continued", code, c.writes)
	}
	var result map[string]any
	if json.NewDecoder(&output).Decode(&result) != nil || result["observed"] != "socket_error" || result["result"] != "FAIL" {
		t.Fatal(result)
	}
}
func TestPersistentTCPEchoRetainsByteAndHardDeadlineBounds(t *testing.T) {
	c := &persistentTCPConn{memoryConn: memoryConn{input: bytes.NewReader(bytes.Repeat([]byte("a"), 70000))}}
	before := time.Now()
	echoTCPBounded(c, "A", 1800*time.Second)
	if c.output.Len() != 65538 || !c.closed || len(c.deadlines) < 3 {
		t.Fatal("echo bounds", c.output.Len(), len(c.deadlines))
	}
	for _, deadline := range c.deadlines {
		if deadline.After(before.Add(1801 * time.Second)) {
			t.Fatal("unbounded deadline")
		}
	}
}

func TestPersistentTCPIdleRefreshNeverExtendsHardLifetime(t *testing.T) {
	start := time.Unix(100, 0)
	hard := start.Add(1800 * time.Second)
	for _, tc := range []struct{ elapsed, want time.Duration }{{0, 30 * time.Second}, {20 * time.Second, 50 * time.Second}, {1790 * time.Second, 1800 * time.Second}, {1810 * time.Second, 1800 * time.Second}} {
		got := tcpDeadline(start.Add(tc.elapsed), hard)
		if !got.Equal(start.Add(tc.want)) {
			t.Fatalf("deadline at %v: %v", tc.elapsed, got)
		}
	}
}
