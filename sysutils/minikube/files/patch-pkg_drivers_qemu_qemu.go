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
@@ -438,18 +457,11 @@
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
