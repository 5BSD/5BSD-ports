--- pkg/proxy/pf/udp_conditional_freebsd.go.orig
+++ pkg/proxy/pf/udp_conditional_freebsd.go
@@ -0,0 +1,151 @@
+//go:build freebsd && cgo
+
+package pf
+
+/*
+#include <sys/types.h>
+#include <sys/ioctl.h>
+#include <sys/stat.h>
+#include <net/if.h>
+#include <netinet/in.h>
+#include <net/pfvar.h>
+#include <errno.h>
+#include <fcntl.h>
+#include <stddef.h>
+#include <stdint.h>
+#include <string.h>
+#include <unistd.h>
+
+#ifndef DIOCUDPSTATECOND
+#error matched K1 PF headers required; no legacy fallback
+#endif
+_Static_assert(PF_UDP_COND_VERSION == 1, "K1 version");
+_Static_assert(sizeof(struct pf_udp_cond_key) == 16, "key ABI");
+_Static_assert(sizeof(struct pfioc_udp_cond) == 1248, "request ABI");
+_Static_assert(offsetof(struct pfioc_udp_cond, key) == 32, "key offset");
+_Static_assert(offsetof(struct pfioc_udp_cond, ifname) == 64, "interface offset");
+_Static_assert(offsetof(struct pfioc_udp_cond, anchor) == 80, "anchor offset");
+_Static_assert(offsetof(struct pfioc_udp_cond, owner) == 1104, "owner offset");
+_Static_assert(offsetof(struct pfioc_udp_cond, generation) == 1168, "generation offset");
+_Static_assert(offsetof(struct pfioc_udp_cond, reserved) == 1232, "tail offset");
+_Static_assert(IOCPARM_LEN(DIOCUDPSTATECOND) == 1248, "ioctl size");
+_Static_assert((DIOCUDPSTATECOND & 0xff) == 240, "command number");
+_Static_assert(IOCGROUP(DIOCUDPSTATECOND) == 'D', "ioctl group");
+_Static_assert((DIOCUDPSTATECOND & IOC_DIRMASK) == IOC_INOUT, "ioctl direction");
+_Static_assert(PF_IN == 1 && PF_OUT == 2 && AF_INET == 2, "native family/direction");
+_Static_assert(PF_SK_WIRE == 0 && PF_SK_STACK == 1, "key order");
+_Static_assert(PF_UDP_COND_DELETED == 1 && PF_UDP_COND_ABSENT == 2 &&
+ PF_UDP_COND_MISMATCH == 3 && PF_UDP_COND_STALE == 4 && PF_UDP_COND_MATCH == 5,
+ "result ABI");
+
+static int udp_cond_open(int *fd) {
+ struct stat st;
+ *fd=open("/dev/pf",O_RDWR|O_CLOEXEC|O_NOFOLLOW);
+ if (*fd<0) return errno;
+ if (fstat(*fd,&st)<0) {int e=errno;close(*fd);*fd=-1;return e;}
+ if (!S_ISCHR(st.st_mode)) {close(*fd);*fd=-1;return ENODEV;}
+ return 0;
+}
+static int udp_cond_acquire(int fd,const char *anchor,uint32_t *ticket) {
+ struct pfioc_rule rules={0};
+ if (strlcpy(rules.anchor,anchor,sizeof(rules.anchor))>=sizeof(rules.anchor)) return EINVAL;
+ if (ioctl(fd,DIOCGETRULES,&rules)<0) return errno;
+ *ticket=rules.ticket;return 0;
+}
+static int udp_cond_end(int fd,uint32_t ticket) {
+ if (ioctl(fd,DIOCXEND,&ticket)<0) return errno;return 0;
+}
+static int udp_cond_close(int fd) {if(close(fd)<0)return errno;return 0;}
+static void udp_cond_init(struct pfioc_udp_cond *q,uint32_t ticket,int out,int dry,int empty) {
+ memset(q,0,sizeof(*q));q->version=PF_UDP_COND_VERSION;q->proto=IPPROTO_UDP;
+ q->ticket=ticket;q->direction=out?PF_OUT:PF_IN;
+ q->flags=(dry?PF_UDP_COND_DRYRUN:0)|(empty?PF_UDP_COND_NO_RULES:0);
+}
+static void udp_cond_key(struct pfioc_udp_cond *q,int index,const void *a0,const void *a1,const void *p0,const void *p1,uint16_t domain) {
+ memcpy(&q->key[index].addr[0],a0,4);memcpy(&q->key[index].addr[1],a1,4);
+ memcpy(&q->key[index].port[0],p0,2);memcpy(&q->key[index].port[1],p1,2);
+ q->key[index].rdomain=domain;q->key[index].af=AF_INET;
+}
+static int udp_cond_apply(int fd,struct pfioc_udp_cond *q) {
+ if(ioctl(fd,DIOCUDPSTATECOND,q)<0)return errno;return 0;
+}
+*/
+import "C"
+
+import (
+	"context"
+	"errors"
+	"syscall"
+	"unsafe"
+)
+
+type nativeUDPConditionalSession struct{ fd C.int }
+
+func conditionalErr(code C.int) error {
+	if code == 0 {
+		return nil
+	}
+	e := syscall.Errno(code)
+	if e == syscall.ENOTTY {
+		return errors.Join(errUDPConditionalUnsupported, e)
+	}
+	return e
+}
+func openNativeUDPConditional() (udpConditionalSession, error) {
+	var fd C.int
+	if err := conditionalErr(C.udp_cond_open(&fd)); err != nil {
+		return nil, err
+	}
+	return &nativeUDPConditionalSession{fd: fd}, nil
+}
+func (s *nativeUDPConditionalSession) acquire(anchor string) (uint32, error) {
+	var a [1024]C.char
+	for i := range anchor {
+		a[i] = C.char(anchor[i])
+	}
+	var ticket C.uint32_t
+	err := conditionalErr(C.udp_cond_acquire(s.fd, &a[0], &ticket))
+	return uint32(ticket), err
+}
+func (s *nativeUDPConditionalSession) end(ticket uint32) error {
+	return conditionalErr(C.udp_cond_end(s.fd, C.uint32_t(ticket)))
+}
+func (s *nativeUDPConditionalSession) close() error {
+	fd := s.fd
+	s.fd = -1
+	return conditionalErr(C.udp_cond_close(fd))
+}
+func condBool(v bool) C.int {
+	if v {
+		return 1
+	}
+	return 0
+}
+func encodeNativeUDPConditional(q udpConditionalWire, ticket uint32) C.struct_pfioc_udp_cond {
+	var native C.struct_pfioc_udp_cond
+	C.udp_cond_init(&native, C.uint32_t(ticket), condBool(q.Out), condBool(q.DryRun), condBool(q.NoRules))
+	C.memcpy(unsafe.Pointer(&native.id), unsafe.Pointer(&q.ID[0]), 8)
+	C.memcpy(unsafe.Pointer(&native.creatorid), unsafe.Pointer(&q.Creator[0]), 4)
+	C.memcpy(unsafe.Pointer(&native.ifname[0]), unsafe.Pointer(&q.Interface[0]), 16)
+	C.memcpy(unsafe.Pointer(&native.anchor[0]), unsafe.Pointer(&q.Anchor[0]), 1024)
+	C.memcpy(unsafe.Pointer(&native.owner[0]), unsafe.Pointer(&q.Owner[0]), 64)
+	C.memcpy(unsafe.Pointer(&native.generation[0]), unsafe.Pointer(&q.Generation[0]), 64)
+	for i := range q.Keys {
+		k := &q.Keys[i]
+		C.udp_cond_key(&native, C.int(i), unsafe.Pointer(&k.Addresses[0][0]), unsafe.Pointer(&k.Addresses[1][0]), unsafe.Pointer(&k.Ports[0][0]), unsafe.Pointer(&k.Ports[1][0]), C.uint16_t(k.RDomain))
+	}
+	return native
+}
+
+func (s *nativeUDPConditionalSession) conditional(q udpConditionalWire, ticket uint32) (udpConditionalOutcome, error) {
+	native := encodeNativeUDPConditional(q, ticket)
+	if err := conditionalErr(C.udp_cond_apply(s.fd, &native)); err != nil {
+		return udpConditionalUnknown, err
+	}
+	return udpConditionalOutcome(native.result), nil
+}
+
+// No current call site. Adding one requires journal eligibility/recovery review.
+func nativeUDPConditional(ctx context.Context, b udpConditionalBatch) ([]udpConditionalOutcome, error) {
+	return runUDPConditional(ctx, b, openNativeUDPConditional)
+}
