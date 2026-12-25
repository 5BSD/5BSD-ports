--- vendor/github.com/shirou/gopsutil/v4/process/process_freebsd.go.orig	2026-12-20 15:31:06 UTC
+++ vendor/github.com/shirou/gopsutil/v4/process/process_freebsd.go
@@ -195,7 +195,7 @@ func (p *Process) GidsWithContext(_ context.Context) (
 	}
 
 	gids := make([]uint32, 0, 3)
-	gids = append(gids, uint32(k.Rgid), uint32(k.Ngroups), uint32(k.Svgid))
+	gids = append(gids, uint32(k.Rgid), uint32(k.Groups[0]), uint32(k.Svgid))
 
 	return gids, nil
 }
