--- pkg/proxy/pf/udp_service_cleanup_freebsd.go.orig
+++ pkg/proxy/pf/udp_service_cleanup_freebsd.go
@@ -0,0 +1,77 @@
+//go:build freebsd && cgo
+
+package pf
+
+/*
+#include <sys/types.h>
+#include <sys/endian.h>
+#include <sys/ioctl.h>
+#include <sys/socket.h>
+#include <sys/stat.h>
+#include <sys/tree.h>
+#include <net/if.h>
+#include <netinet/in.h>
+#include <net/pfvar.h>
+#include <errno.h>
+#include <fcntl.h>
+#include <stdint.h>
+#include <string.h>
+#include <unistd.h>
+static int udp_existing_open(int *fd) {
+ struct stat st;
+ *fd=open("/dev/pf",O_RDWR|O_CLOEXEC|O_NOFOLLOW);
+ if(*fd<0)return errno;
+ if(fstat(*fd,&st)<0){int e=errno;close(*fd);return e;}
+ if(!S_ISCHR(st.st_mode)){close(*fd);return ENODEV;}
+ return 0;
+}
+static int udp_existing_delete(int fd,uint64_t id,uint32_t creator,unsigned *removed) {
+ struct pfioc_state_kill q;
+ memset(&q,0,sizeof(q));
+ q.psk_pfcmp.id=htobe64(id);q.psk_pfcmp.creatorid=htonl(creator);
+ if(ioctl(fd,DIOCKILLSTATES,&q)<0)return errno;
+ *removed=q.psk_killed;
+ return 0;
+}
+*/
+import "C"
+import (
+	"context"
+	"errors"
+	"fmt"
+	"syscall"
+)
+
+func removeUDPExistingStates(ctx context.Context, ids []udpExistingStateID) (deleted int, err error) {
+	for _, id := range ids {
+		if id.ID == 0 || id.Creator == 0 {
+			return 0, fmt.Errorf("zero PF state identity")
+		}
+	}
+	if err = ctx.Err(); err != nil {
+		return
+	}
+	var fd C.int
+	if e := C.udp_existing_open(&fd); e != 0 {
+		return 0, syscall.Errno(e)
+	}
+	defer func() {
+		if rc, e := C.close(fd); rc != 0 {
+			err = errors.Join(err, e)
+		}
+	}()
+	for _, id := range ids {
+		if err = ctx.Err(); err != nil {
+			return
+		}
+		var n C.uint
+		if e := C.udp_existing_delete(fd, C.uint64_t(id.ID), C.uint32_t(id.Creator), &n); e != 0 {
+			return deleted, syscall.Errno(e)
+		}
+		if n > 1 {
+			return deleted, fmt.Errorf("unexpected exact state deletion count")
+		}
+		deleted += int(n)
+	}
+	return
+}
