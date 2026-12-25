--- vendor/github.com/bytedance/sonic/loader/mmap_unix.go.orig
+++ vendor/github.com/bytedance/sonic/loader/mmap_unix.go
@@ -31,7 +31,7 @@
 
 
 func mmap(nb int) uintptr {
-    if m, _, e := syscall.RawSyscall6(syscall.SYS_MMAP, 0, uintptr(nb), _RW, _AP, 0, 0); e != 0 {
+    if m, _, e := syscall.RawSyscall6(syscall.SYS_MMAP, 0, uintptr(nb), _RW, _AP, ^uintptr(0), 0); e != 0 {
         panic(e)
     } else {
         return m
