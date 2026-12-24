--- internal/factory/container/container.go.orig
+++ internal/factory/container/container.go
@@ -674,7 +674,15 @@ func (c *container) SpecSetupCapabilities(caps *types.Capability, defaultCaps capabilities.Capabilities, addInheritableCapabilities bool) error {
 	capabilitiesList, err := getOCICapabilitiesList()
 	if err != nil {
 		return fmt.Errorf("get OCI capabilities list: %w", err)
 	}
+	if len(capabilitiesList) == 0 &&
+		(len(defaultCaps) != 0 || len(caps.GetAddCapabilities()) != 0 || len(caps.GetDropCapabilities()) != 0) {
+		return fmt.Errorf("OCI Linux capabilities are not supported on this platform; cannot honor add=%v drop=%v",
+			caps.GetAddCapabilities(), caps.GetDropCapabilities())
+	}
+	if len(capabilitiesList) == 0 {
+		return nil
+	}
 
 	// Add/drop all capabilities if "all" is specified, so that
 	// following individual add/drop could still work. E.g.
