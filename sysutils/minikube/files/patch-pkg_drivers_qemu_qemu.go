--- pkg/drivers/qemu/qemu.go
+++ pkg/drivers/qemu/qemu.go
@@ -95,6 +95,25 @@
 	ExtraDisks            int
 }
 
+// networkArgs returns the networking arguments used to start QEMU.
+// Builtin networking is reached via loopback (GetIP and port allocation use
+// 127.0.0.1); exposing its SSH and Docker API listeners on other interfaces
+// would bypass that local-only connection model.
+func (d *Driver) networkArgs() ([]string, error) {
+	switch d.Network {
+	case "builtin", "user":
+		return []string{
+			"-nic", fmt.Sprintf("user,model=virtio,hostfwd=tcp:127.0.0.1:%d-:22,hostfwd=tcp:127.0.0.1:%d-:2376,hostname=%s", d.SSHPort, d.EnginePort, d.GetMachineName()),
+		}, nil
+	case "socket_vmnet":
+		return []string{
+			"-device", fmt.Sprintf("virtio-net-pci,netdev=net0,mac=%s", d.MACAddress), "-netdev", "socket,id=net0,fd=3",
+		}, nil
+	default:
+		return nil, fmt.Errorf("unknown network: %s", d.Network)
+	}
+}
+
 func (d *Driver) GetMachineName() string {
 	return d.MachineName
 }
@@ -180,33 +199,57 @@
 	return process.Signal(syscall.Signal(0))
 }
 
+// pidFileRunning reports stopped only for a missing pidfile or an absent
+// process. It deliberately leaves stale files in place: unlinking after a
+// liveness check can remove a replacement written by a concurrent start.
+func pidFileRunning(path string, readFile func(string) ([]byte, error), probe func(int) error) (bool, error) {
+	p, err := readFile(path)
+	if err != nil {
+		if errors.Is(err, os.ErrNotExist) {
+			return false, nil
+		}
+		return false, fmt.Errorf("read QEMU pidfile %s: %w", path, err)
+	}
+	pid, err := strconv.Atoi(strings.TrimSpace(string(p)))
+	if err != nil {
+		return false, fmt.Errorf("invalid QEMU pidfile %s: %w", path, err)
+	}
+	if pid <= 0 {
+		return false, fmt.Errorf("invalid QEMU pid %d in %s", pid, path)
+	}
+	if err := probe(pid); err != nil {
+		if errors.Is(err, syscall.ESRCH) {
+			return false, nil
+		}
+		return false, fmt.Errorf("check QEMU pid %d: %w", pid, err)
+	}
+	return true, nil
+}
+
 func (d *Driver) GetState() (state.State, error) {
-	if runtime.GOOS != "windows" {
-		if _, err := os.Stat(d.pidfilePath()); err != nil {
-			return state.Stopped, nil
-		}
-		p, err := os.ReadFile(d.pidfilePath())
+	return d.getState(os.ReadFile, checkPid, d.RunQMPCommand,
+		func(f func() error) error { return retry.Expo(f, time.Second, 10*time.Second) }, runtime.GOOS == "windows")
+}
+
+func (d *Driver) getState(read func(string) ([]byte, error), probe func(int) error,
+	qmp func(string) (map[string]interface{}, error), retryQuery func(func() error) error, windows bool) (state.State, error) {
+	if !windows {
+		running, err := pidFileRunning(d.pidfilePath(), read, probe)
 		if err != nil {
 			return state.Error, err
 		}
-		pid, err := strconv.Atoi(strings.TrimSpace(string(p)))
-		if err != nil {
-			return state.Error, err
-		}
-		if err := checkPid(pid); err != nil {
-			// No pid, remove pidfile
-			os.Remove(d.pidfilePath())
+		if !running {
 			return state.Stopped, nil
 		}
 	}
 	var ret map[string]interface{}
 	queryStatus := func() (err error) {
-		ret, err = d.RunQMPCommand("query-status")
+		ret, err = qmp("query-status")
 		return err
 	}
 	// on arm64 Macs the monitor may refuse connection for a second after creating the cluster, resulting in addons
 	// not being enabled, a simple retry resolves this, see: https://github.com/kubernetes/minikube/issues/17396
-	if err := retry.Expo(queryStatus, 1*time.Second, 10*time.Second); err != nil {
+	if err := retryQuery(queryStatus); err != nil {
 		return state.Error, err
 	}
 
@@ -438,18 +481,11 @@
 		"-pidfile", d.pidfilePath(),
 	)
 
-	switch d.Network {
-	case "builtin", "user":
-		startCmd = append(startCmd,
-			"-nic", fmt.Sprintf("user,model=virtio,hostfwd=tcp::%d-:22,hostfwd=tcp::%d-:2376,hostname=%s", d.SSHPort, d.EnginePort, d.GetMachineName()),
-		)
-	case "socket_vmnet":
-		startCmd = append(startCmd,
-			"-device", fmt.Sprintf("virtio-net-pci,netdev=net0,mac=%s", d.MACAddress), "-netdev", "socket,id=net0,fd=3",
-		)
-	default:
-		return fmt.Errorf("unknown network: %s", d.Network)
-	}
+	networkArgs, err := d.networkArgs()
+	if err != nil {
+		return err
+	}
+	startCmd = append(startCmd, networkArgs...)
 
 	if runtime.GOOS != "windows" {
 		startCmd = append(startCmd,
@@ -780,94 +816,92 @@
 	return ccRoot, nil
 }
 
+// qmpExchange reads a stream, not individual Read calls: QMP messages may be
+// fragmented, coalesced, or preceded by asynchronous events. The timeout is
+// absolute for the greeting and both commands; the 1 MiB read limit is
+// cumulative across the entire connection.
+func qmpExchange(conn net.Conn, command string, timeout time.Duration) (map[string]interface{}, error) {
+	if err := conn.SetDeadline(time.Now().Add(timeout)); err != nil {
+		return nil, fmt.Errorf("set QMP deadline: %w", err)
+	}
+	dec := json.NewDecoder(io.LimitReader(conn, 1024*1024))
+	enc := json.NewEncoder(conn)
+	var greeting map[string]json.RawMessage
+	if err := dec.Decode(&greeting); err != nil {
+		return nil, fmt.Errorf("read QMP greeting: %w", err)
+	}
+	var greetingObject map[string]json.RawMessage
+	if value, ok := greeting["QMP"]; !ok || json.Unmarshal(value, &greetingObject) != nil || greetingObject == nil {
+		return nil, fmt.Errorf("invalid QMP greeting")
+	}
+	exchange := func(name string) (map[string]interface{}, error) {
+		if err := enc.Encode(map[string]string{"execute": name}); err != nil {
+			return nil, fmt.Errorf("write QMP %s: %w", name, err)
+		}
+		for events := 0; ; {
+			var msg map[string]json.RawMessage
+			if err := dec.Decode(&msg); err != nil {
+				return nil, fmt.Errorf("read QMP %s: %w", name, err)
+			}
+			if rawEvent, ok := msg["event"]; ok {
+				var event string
+				_, hasReturn := msg["return"]
+				_, hasErr := msg["error"]
+				if json.Unmarshal(rawEvent, &event) != nil || event == "" || hasReturn || hasErr {
+					return nil, fmt.Errorf("invalid QMP event")
+				}
+				events++
+				if events > 128 {
+					return nil, fmt.Errorf("too many QMP events for %s", name)
+				}
+				continue
+			}
+			raw, hasReturn := msg["return"]
+			rawErr, hasErr := msg["error"]
+			if hasReturn == hasErr {
+				return nil, fmt.Errorf("invalid QMP %s response", name)
+			}
+			if hasErr {
+				var e struct {
+					Class string `json:"class"`
+					Desc  string `json:"desc"`
+				}
+				if json.Unmarshal(rawErr, &e) != nil || e.Class == "" || e.Desc == "" {
+					return nil, fmt.Errorf("invalid QMP %s error", name)
+				}
+				return nil, fmt.Errorf("QMP %s: %s: %s", name, e.Class, e.Desc)
+			}
+			var result map[string]interface{}
+			if err := json.Unmarshal(raw, &result); err != nil || result == nil {
+				return nil, fmt.Errorf("invalid QMP %s return", name)
+			}
+			return result, nil
+		}
+	}
+	caps, err := exchange("qmp_capabilities")
+	if err != nil {
+		return nil, err
+	}
+	if len(caps) != 0 {
+		return nil, fmt.Errorf("qmp_capabilities returned unexpected fields")
+	}
+	result, err := exchange(command)
+	if err != nil {
+		return nil, err
+	}
+	if !strings.HasPrefix(command, "query-") && len(result) != 0 {
+		return nil, fmt.Errorf("%s returned unexpected fields", command)
+	}
+	return result, nil
+}
+
 func (d *Driver) RunQMPCommand(command string) (map[string]interface{}, error) {
-	// connect to monitor
-	conn, err := net.Dial("unix", d.monitorPath())
+	conn, err := net.DialTimeout("unix", d.monitorPath(), 5*time.Second)
 	if err != nil {
 		return nil, errors.Wrap(err, "connect")
 	}
 	defer conn.Close()
-
-	// initial QMP response
-	var buf [1024]byte
-	nr, err := conn.Read(buf[:])
-	if err != nil {
-		return nil, errors.Wrap(err, "read initial resp")
-	}
-	type qmpInitialResponse struct {
-		QMP struct {
-			Version struct {
-				QEMU struct {
-					Micro int `json:"micro"`
-					Minor int `json:"minor"`
-					Major int `json:"major"`
-				} `json:"qemu"`
-				Package string `json:"package"`
-			} `json:"version"`
-			Capabilities []string `json:"capabilities"`
-		} `jason:"QMP"`
-	}
-
-	var initialResponse qmpInitialResponse
-	if err := json.Unmarshal(buf[:nr], &initialResponse); err != nil {
-		return nil, errors.Wrap(err, "unmarshal initial resp")
-	}
-
-	// run 'qmp_capabilities' to switch to command mode
-	// { "execute": "qmp_capabilities" }
-	type qmpCommand struct {
-		Command string `json:"execute"`
-	}
-	jsonCommand, err := json.Marshal(qmpCommand{Command: "qmp_capabilities"})
-	if err != nil {
-		return nil, errors.Wrap(err, "marshal qmp_capabilities")
-	}
-	if _, err := conn.Write(jsonCommand); err != nil {
-		return nil, errors.Wrap(err, "write qmp_capabilities")
-	}
-	nr, err = conn.Read(buf[:])
-	if err != nil {
-		return nil, errors.Wrap(err, "read qmp_capabilities resp")
-	}
-	type qmpResponse struct {
-		Return map[string]interface{} `json:"return"`
-	}
-	var response qmpResponse
-	if err := json.Unmarshal(buf[:nr], &response); err != nil {
-		return nil, errors.Wrap(err, "unmarshal qmp_capabilities resp")
-	}
-	// expecting empty response
-	if len(response.Return) != 0 {
-		return nil, fmt.Errorf("qmp_capabilities failed: %v", response.Return)
-	}
-
-	// { "execute": command }
-	jsonCommand, err = json.Marshal(qmpCommand{Command: command})
-	if err != nil {
-		return nil, errors.Wrap(err, "marshal command")
-	}
-	if _, err := conn.Write(jsonCommand); err != nil {
-		return nil, errors.Wrap(err, "write command")
-	}
-	nr, err = conn.Read(buf[:])
-	if err != nil {
-		return nil, errors.Wrap(err, "read command resp")
-	}
-
-	// Sometimes QEMU returns two JSON objects with the first object being the command response
-	// and the second object being an event log (unimportant)
-	firstRespObj := strings.Split(string(buf[:nr]), "\n")[0]
-	if err := json.Unmarshal([]byte(firstRespObj), &response); err != nil {
-		return nil, errors.Wrap(err, "unmarshal command resp")
-	}
-	if strings.HasPrefix(command, "query-") {
-		return response.Return, nil
-	}
-	// non-query commands should return an empty response
-	if len(response.Return) != 0 {
-		return nil, fmt.Errorf("%s failed: %v", command, response.Return)
-	}
-	return response.Return, nil
+	return qmpExchange(conn, command, 10*time.Second)
 }
 
 func WaitForTCPWithDelay(addr string, duration time.Duration) error {
