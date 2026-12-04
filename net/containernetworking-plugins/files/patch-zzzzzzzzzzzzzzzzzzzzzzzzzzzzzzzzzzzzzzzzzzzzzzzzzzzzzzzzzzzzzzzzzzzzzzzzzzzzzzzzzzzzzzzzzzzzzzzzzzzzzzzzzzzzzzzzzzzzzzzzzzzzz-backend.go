--- plugins/ipam/host-local/backend/disk/backend.go
+++ plugins/ipam/host-local/backend/disk/backend.go
@@ -147,9 +147,8 @@
 }
 
 // scanLeases visits direct-child regular lease files only. The store directory
-// must be protected from uncooperative mutation; the type check and ReadFile
-// are not an atomic no-follow operation.
-func (s *Store) scanLeases(visit func(string, net.IP, []byte) error) error {
+// must be protected from uncooperative mutation, particularly before removal.
+func (s *Store) scanLeases(matches []string, visit func(string, net.IP, []bool) error) error {
 	entries, err := os.ReadDir(s.dataDir)
 	if err != nil {
 		return fmt.Errorf("read lease directory %s: %w", s.dataDir, err)
@@ -161,16 +160,9 @@
 			continue
 		}
 		path := filepath.Join(s.dataDir, entry.Name())
-		info, err := entry.Info()
-		if err == nil && !info.Mode().IsRegular() {
-			err = fmt.Errorf("not a regular lease file")
-		}
+		data, err := matchLeaseFile(path, matches)
 		if err == nil {
-			var data []byte
-			data, err = ioutil.ReadFile(path)
-			if err == nil {
-				err = visit(path, ip, data)
-			}
+			err = visit(path, ip, data)
 		}
 		if err != nil && first == nil {
 			first = fmt.Errorf("lease %s: %w", path, err)
@@ -181,8 +173,8 @@
 
 func (s *Store) FindByKey(id string, ifname string, match string) (bool, error) {
 	found := false
-	err := s.scanLeases(func(_ string, _ net.IP, data []byte) error {
-		if strings.TrimSpace(string(data)) == match {
+	err := s.scanLeases([]string{match}, func(_ string, _ net.IP, data []bool) error {
+		if data[0] {
 			found = true
 		}
 		return nil
@@ -211,8 +203,8 @@
 
 func (s *Store) ReleaseByKey(id string, ifname string, match string) (bool, error) {
 	found := false
-	err := s.scanLeases(func(path string, _ net.IP, data []byte) error {
-		if strings.TrimSpace(string(data)) != match {
+	err := s.scanLeases([]string{match}, func(path string, _ net.IP, data []bool) error {
+		if !data[0] {
 			return nil
 		}
 		if err := os.Remove(path); err != nil {
@@ -243,9 +235,8 @@
 	var ips []net.IP
 	match := strings.TrimSpace(id) + LineBreak + ifname
 	matchOld := strings.TrimSpace(id)
-	err := s.scanLeases(func(_ string, ip net.IP, data []byte) error {
-		value := strings.TrimSpace(string(data))
-		if value == match || value == matchOld {
+	err := s.scanLeases([]string{match, matchOld}, func(_ string, ip net.IP, data []bool) error {
+		if data[0] || data[1] {
 			ips = append(ips, ip)
 		}
 		return nil
