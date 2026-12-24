// Static IPv4 UDP/TCP lab fixture. Existing /probe modes remain independent.
package main

import (
	"bufio"
	"bytes"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"os"
	"strconv"
	"strings"
	"time"
)

type packetConn interface {
	LocalAddr() net.Addr
	WriteToUDP([]byte, *net.UDPAddr) (int, error)
	ReadFromUDP([]byte) (int, *net.UDPAddr, error)
	SetReadDeadline(time.Time) error
	SetWriteDeadline(time.Time) error
}
type request struct {
	Phase  string `json:"phase"`
	Expect string `json:"expect"`
	Tag    string `json:"tag,omitempty"`
}

func validateRequest(r request) error {
	if len(r.Phase) == 0 || len(r.Phase) > 256 {
		return errors.New("bounded nonempty phase required")
	}
	if r.Expect != "reply" && r.Expect != "timeout" {
		return errors.New("expect reply or timeout")
	}
	if r.Expect == "reply" && r.Tag != "A" && r.Tag != "B" {
		return errors.New("reply requires tag A or B")
	}
	return nil
}
func tuple(a *net.UDPAddr) []any {
	if a == nil {
		return nil
	}
	return []any{a.IP.String(), a.Port}
}
func samePeer(a, b *net.UDPAddr) bool {
	return a != nil && b != nil && a.IP.Equal(b.IP) && a.Port == b.Port && a.Zone == b.Zone
}
func token() (string, error) {
	var value [16]byte
	if _, err := rand.Read(value[:]); err != nil {
		return "", err
	}
	return hex.EncodeToString(value[:]), nil
}
func observe(c packetConn, destination *net.UDPAddr, r request, timeout time.Duration, tok string) map[string]any {
	started := time.Now()
	local, _ := c.LocalAddr().(*net.UDPAddr)
	result := map[string]any{"phase": r.Phase, "source": tuple(local), "destination": tuple(destination), "token": tok, "expect": r.Expect, "expected_tag": r.Tag, "timeout_seconds": timeout.Seconds()}
	ignored := []map[string]any{}
	finish := func(observed string, err error) map[string]any {
		result["observed"] = observed
		result["ignored_datagrams"] = ignored
		result["elapsed_seconds"] = time.Since(started).Seconds()
		if err != nil {
			result["error"] = err.Error()
		}
		result["result"] = "FAIL"
		if observed == r.Expect && (r.Expect == "timeout" || result["tag"] == r.Tag) {
			result["result"] = "PASS"
		}
		return result
	}
	if err := c.SetWriteDeadline(started.Add(timeout)); err != nil {
		return finish("socket_error", err)
	}
	n, err := c.WriteToUDP([]byte(tok), destination)
	if err != nil {
		return finish("socket_error", err)
	}
	if n != len(tok) {
		return finish("socket_error", io.ErrShortWrite)
	}
	deadline := started.Add(timeout)
	for {
		if err := c.SetReadDeadline(deadline); err != nil {
			return finish("socket_error", err)
		}
		data := make([]byte, 4096)
		n, peer, err := c.ReadFromUDP(data)
		if err != nil {
			var networkError net.Error
			if errors.As(err, &networkError) && networkError.Timeout() {
				return finish("timeout", nil)
			}
			return finish("socket_error", err)
		}
		payload := data[:n]
		current := bytes.Equal(payload, []byte("A "+tok)) || bytes.Equal(payload, []byte("B "+tok))
		if current {
			result["tag"] = string(payload[:1])
			result["peer"] = tuple(peer)
			result["payload_hex"] = hex.EncodeToString(payload)
			if !samePeer(peer, destination) {
				return finish("unexpected_reply", errors.New("current-token reply from unexpected peer"))
			}
			return finish("reply", nil)
		}
		ignored = append(ignored, map[string]any{"peer": tuple(peer), "payload_hex": hex.EncodeToString(payload)})
		if len(ignored) >= 32 {
			return finish("unexpected_datagrams", errors.New("too many unexpected datagrams"))
		}
	}
}
func runClient(c packetConn, destination *net.UDPAddr, timeout time.Duration, input io.Reader, output io.Writer, newToken func() (string, error)) int {
	scanner := bufio.NewScanner(input)
	scanner.Buffer(make([]byte, 4096), 65536)
	encoder := json.NewEncoder(output)
	probes, failures := 0, 0
	for scanner.Scan() {
		var r request
		decoder := json.NewDecoder(strings.NewReader(scanner.Text()))
		decoder.DisallowUnknownFields()
		err := decoder.Decode(&r)
		if err == nil {
			var extra any
			if decoder.Decode(&extra) != io.EOF {
				err = errors.New("one JSON command per line required")
			}
		}
		if err == nil {
			err = validateRequest(r)
		}
		if err != nil {
			encoder.Encode(map[string]any{"event": "input_error", "error": err.Error(), "result": "FAIL"})
			return 2
		}
		tok, err := newToken()
		if err != nil {
			encoder.Encode(map[string]any{"event": "token_error", "error": err.Error(), "result": "FAIL"})
			return 2
		}
		result := observe(c, destination, r, timeout, tok)
		probes++
		if result["result"] != "PASS" {
			failures++
		}
		if encoder.Encode(result) != nil {
			return 2
		}
	}
	if scanner.Err() != nil {
		encoder.Encode(map[string]any{"event": "input_error", "error": scanner.Err().Error(), "result": "FAIL"})
		return 2
	}
	verdict := "PASS"
	if probes == 0 || failures != 0 {
		verdict = "FAIL"
	}
	if encoder.Encode(map[string]any{"event": "summary", "probes": probes, "failures": failures, "result": verdict}) != nil {
		return 2
	}
	if verdict == "FAIL" {
		return 1
	}
	return 0
}
func ipv4(value string, port int) (*net.UDPAddr, error) {
	ip := net.ParseIP(value)
	if ip == nil || ip.To4() == nil || port < 1 || port > 65535 {
		return nil, errors.New("numeric IPv4 address and port 1..65535 required")
	}
	return &net.UDPAddr{IP: ip.To4(), Port: port}, nil
}
func tcpDeadline(now, hard time.Time) time.Time {
	next := now.Add(30 * time.Second)
	if hard.Before(next) {
		return hard
	}
	return next
}
func echoTCP(c net.Conn, tag string) { echoTCPBounded(c, tag, 30*time.Second) }
func echoTCPBounded(c net.Conn, tag string, lifetime time.Duration) {
	defer c.Close()
	hard := time.Now().Add(lifetime)
	deadline := func() error {
		return c.SetDeadline(tcpDeadline(time.Now(), hard))
	}
	if deadline() != nil {
		return
	}
	if _, err := io.WriteString(c, tag+" "); err != nil {
		return
	}
	// Absolute lifetime, bounded bytes and a refreshed idle deadline. No restart.
	remaining := 65536
	buffer := make([]byte, 4096)
	for remaining > 0 {
		if deadline() != nil {
			return
		}
		limit := len(buffer)
		if remaining < limit {
			limit = remaining
		}
		n, err := c.Read(buffer[:limit])
		if n > 0 {
			if deadline() != nil {
				return
			}
			written, e := c.Write(buffer[:n])
			if e != nil || written != n {
				return
			}
			remaining -= n
		}
		if err != nil || n == 0 {
			return
		}
	}
}

// Exactly one supplied connection; this function has no dial/reconnect path.
func runTCPClient(c net.Conn, destination *net.UDPAddr, timeout time.Duration, input io.Reader, output io.Writer, newToken func() (string, error)) int {
	defer c.Close()
	local, ok := c.LocalAddr().(*net.TCPAddr)
	if !ok {
		return 2
	}
	peer, ok := c.RemoteAddr().(*net.TCPAddr)
	if !ok || !peer.IP.Equal(destination.IP) || peer.Port != destination.Port {
		return 2
	}
	connection, err := newToken()
	if err != nil {
		return 2
	}
	scanner := bufio.NewScanner(input)
	scanner.Buffer(make([]byte, 4096), 65536)
	enc := json.NewEncoder(output)
	count := 0
	failures := 0
	backend := ""
	for scanner.Scan() {
		var r request
		d := json.NewDecoder(strings.NewReader(scanner.Text()))
		d.DisallowUnknownFields()
		err = d.Decode(&r)
		var extra any
		if err != nil || d.Decode(&extra) != io.EOF || validateRequest(r) != nil || r.Expect != "reply" {
			enc.Encode(map[string]any{"event": "input_error", "result": "FAIL"})
			return 2
		}
		tok, e := newToken()
		if e != nil {
			return 2
		}
		count++
		result := map[string]any{"phase": r.Phase, "expect": "reply", "token": tok, "source": []any{local.IP.String(), local.Port}, "destination": tuple(destination), "peer": tuple(destination), "protocol": "tcp", "connection_id": connection, "sequence": count, "connections": 1, "result": "FAIL", "observed": "socket_error"}
		err = c.SetDeadline(time.Now().Add(timeout))
		if err == nil {
			var n int
			n, err = c.Write([]byte(tok))
			if err == nil && n != len(tok) {
				err = io.ErrShortWrite
			}
		}
		if err == nil && count == 1 {
			prefix := make([]byte, 2)
			_, err = io.ReadFull(c, prefix)
			if err == nil {
				if string(prefix) != "A " && string(prefix) != "B " {
					err = errors.New("invalid TCP backend prefix")
				} else {
					backend = string(prefix[:1])
				}
			}
		}
		if err == nil {
			reply := make([]byte, len(tok))
			_, err = io.ReadFull(c, reply)
			if err == nil && string(reply) != tok {
				err = errors.New("TCP echo token mismatch")
			}
		}
		if err == nil {
			result["observed"] = "reply"
			result["tag"] = backend
			if backend == r.Tag {
				result["result"] = "PASS"
			}
		} else {
			result["error"] = err.Error()
		}
		if result["result"] != "PASS" {
			failures++
		}
		if enc.Encode(result) != nil {
			return 2
		}
		// A failed stream is terminal: never silently reconnect or resynchronize.
		if failures != 0 {
			break
		}
	}
	if scanner.Err() != nil {
		return 2
	}
	verdict := "PASS"
	if count == 0 || failures > 0 {
		verdict = "FAIL"
	}
	if enc.Encode(map[string]any{"event": "summary", "result": verdict, "probes": count, "failures": failures, "connections": 1, "connection_id": connection}) != nil {
		return 2
	}
	if verdict != "PASS" {
		return 1
	}
	return 0
}
func serve(address *net.UDPAddr, tag string) error {
	udp, err := net.ListenUDP("udp4", address)
	if err != nil {
		return err
	}
	defer udp.Close()
	tcp, err := net.ListenTCP("tcp4", &net.TCPAddr{IP: address.IP, Port: address.Port})
	if err != nil {
		return err
	}
	defer tcp.Close()
	failures := make(chan error, 2)
	slots := make(chan struct{}, 16)
	go func() {
		for {
			c, err := tcp.Accept()
			if err != nil {
				failures <- err
				return
			}
			select {
			case slots <- struct{}{}:
				go func() { defer func() { <-slots }(); echoTCPBounded(c, tag, 1800*time.Second) }()
			default:
				c.Close()
			}
		}
	}()
	go func() {
		data := make([]byte, 4096)
		for {
			n, peer, err := udp.ReadFromUDP(data)
			if err != nil {
				failures <- err
				return
			}
			if err = udp.SetWriteDeadline(time.Now().Add(10 * time.Second)); err != nil {
				failures <- err
				return
			}
			if _, err = udp.WriteToUDP(append([]byte(tag+" "), data[:n]...), peer); err != nil {
				failures <- err
				return
			}
		}
	}()
	if err := json.NewEncoder(os.Stdout).Encode(map[string]any{"event": "listening", "address": tuple(address), "tag": tag, "protocols": []string{"udp", "tcp"}}); err != nil {
		return err
	}
	return <-failures
}
func tcpClient(address *net.UDPAddr, timeout time.Duration, tok, tag string) error {
	if tag != "A" && tag != "B" {
		return errors.New("expected TCP backend tag A or B required")
	}
	if len(tok) != 32 {
		return errors.New("32-character hex token required")
	}
	if _, err := hex.DecodeString(tok); err != nil {
		return err
	}
	c, err := net.DialTimeout("tcp4", net.JoinHostPort(address.IP.String(), strconv.Itoa(address.Port)), timeout)
	if err != nil {
		return err
	}
	defer c.Close()
	if err = c.SetDeadline(time.Now().Add(timeout)); err != nil {
		return err
	}
	sent, err := io.Copy(c, strings.NewReader(tok))
	if err != nil {
		return err
	}
	if sent != int64(len(tok)) {
		return io.ErrShortWrite
	}
	reply := make([]byte, len(tok)+2)
	if _, err = io.ReadFull(c, reply); err != nil {
		return err
	}
	if string(reply) != tag+" "+tok {
		return errors.New("TCP echo token mismatch")
	}
	fmt.Println(tok)
	return nil
}
func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "serve, client, tcp-client or identity required")
		os.Exit(64)
	}
	mode := os.Args[1]
	flags := flag.NewFlagSet(mode, flag.ExitOnError)
	address := flags.String("address", "0.0.0.0", "IPv4 bind address")
	destination := flags.String("destination", "", "IPv4 destination")
	port := flags.Int("port", 0, "port")
	source := flags.String("source-address", "", "IPv4 source")
	sourcePort := flags.Int("source-port", 0, "source port")
	tag := flags.String("tag", "", "A or B")
	seconds := flags.Float64("timeout", 10, "probe seconds")
	lifetime := flags.Int("lifetime", 1800, "hard client lifetime seconds")
	tok := flags.String("token", "", "TCP echo token")
	flags.Parse(os.Args[2:])
	var err error
	if flags.NArg() != 0 {
		err = errors.New("unexpected positional arguments")
	} else {
		switch mode {
		case "tcp-persistent-capabilities":
			err = json.NewEncoder(os.Stdout).Encode(map[string]any{"protocol": "tcp-persistent-v1", "connections": 1, "server_hard_lifetime_seconds": 1800, "server_idle_seconds": 30})
		case "identity":
			var executable string
			executable, err = os.Executable()
			if err == nil {
				var data []byte
				data, err = os.ReadFile(executable)
				if err == nil {
					fmt.Printf("%x\n", sha256.Sum256(data))
				}
			}
		case "serve":
			if *tag != "A" && *tag != "B" {
				err = errors.New("tag A or B required")
				break
			}
			var a *net.UDPAddr
			a, err = ipv4(*address, *port)
			if err == nil {
				err = serve(a, *tag)
			}
		case "client", "tcp-client", "tcp-persistent-client":
			if !(*seconds > 0 && *seconds <= 120) || *lifetime < 1 || *lifetime > 3600 {
				err = errors.New("invalid timeout/lifetime")
				break
			}
			timer := time.AfterFunc(time.Duration(*lifetime)*time.Second, func() { os.Exit(124) })
			defer timer.Stop()
			var d *net.UDPAddr
			d, err = ipv4(*destination, *port)
			if err != nil {
				break
			}
			if mode == "tcp-client" {
				err = tcpClient(d, time.Duration(*seconds*float64(time.Second)), *tok, *tag)
				break
			}
			var a *net.UDPAddr
			a, err = ipv4(*source, *sourcePort)
			if err != nil {
				break
			}
			if mode == "tcp-persistent-client" {
				dialer := net.Dialer{Timeout: time.Duration(*seconds * float64(time.Second)), LocalAddr: &net.TCPAddr{IP: a.IP, Port: a.Port}}
				var connection net.Conn
				connection, err = dialer.Dial("tcp4", d.String())
				if err != nil {
					break
				}
				code := runTCPClient(connection, d, time.Duration(*seconds*float64(time.Second)), os.Stdin, os.Stdout, token)
				os.Exit(code)
			}
			var c *net.UDPConn
			c, err = net.ListenUDP("udp4", a)
			if err != nil {
				break
			}
			code := runClient(c, d, time.Duration(*seconds*float64(time.Second)), os.Stdin, os.Stdout, token)
			c.Close()
			os.Exit(code)
		default:
			err = errors.New("unknown mode")
		}
	}
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
