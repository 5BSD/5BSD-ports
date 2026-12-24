--- pkg/proxy/pf/udp_inventory_freebsd.go.orig
+++ pkg/proxy/pf/udp_inventory_freebsd.go
@@ -0,0 +1,288 @@
+//go:build freebsd && cgo
+
+package pf
+
+/*
+#include <sys/types.h>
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
+#include <stddef.h>
+#include <stdlib.h>
+#include <string.h>
+#include <unistd.h>
+
+_Static_assert(sizeof(struct pfsync_state)==264,"PF state ABI");
+_Static_assert(sizeof(struct pfsync_state_key)==40,"PF key ABI");
+_Static_assert(offsetof(struct pfsync_state,ifname)==8,"interface ABI");
+_Static_assert(offsetof(struct pfsync_state,key)==24,"keys ABI");
+_Static_assert(offsetof(struct pfsync_state,creatorid)==236,"creator ABI");
+_Static_assert(offsetof(struct pfsync_state,proto)==251,"protocol ABI");
+_Static_assert(offsetof(struct pfsync_state,direction)==252,"direction ABI");
+_Static_assert(offsetof(struct pfsync_state_key,port)==32,"ports ABI");
+_Static_assert(offsetof(struct pfsync_state_key,rdomain)==36,"domain ABI");
+_Static_assert(offsetof(struct pfsync_state_key,af)==38,"family ABI");
+_Static_assert(IFNAMSIZ==16 && AF_INET==2 && AF_INET6==28,"name/family ABI");
+_Static_assert(PF_SK_WIRE==0 && PF_SK_STACK==1 && PF_IN==1 && PF_OUT==2,"key/direction ABI");
+_Static_assert(IOCPARM_LEN(DIOCGETSTATUS)==sizeof(struct PF_KTAG(pf_status)),"status ioctl size");
+_Static_assert(IOCGROUP(DIOCGETSTATUS)=='D' && (DIOCGETSTATUS&0xff)==21 &&
+ (DIOCGETSTATUS&IOC_DIRMASK)==IOC_INOUT,"status ioctl identity");
+_Static_assert(IOCPARM_LEN(DIOCGETSTATES)==sizeof(struct pfioc_states),"inventory ioctl size");
+_Static_assert(IOCGROUP(DIOCGETSTATES)=='D' && (DIOCGETSTATES&0xff)==25 &&
+ (DIOCGETSTATES&IOC_DIRMASK)==IOC_INOUT,"inventory ioctl identity");
+
+// This process-private copy avoids accessing packed native integers through
+// unaligned pointers. Numeric conversion is performed once, in Go.
+struct udp_inventory_row {
+ uint8_t id[8],creator[4],ifname[16],proto,direction,family[2];
+ uint8_t address[2][2][16],port[2][2][2],rdomain[2][2];
+};
+static void udp_inventory_copy(const struct pfsync_state *s,struct udp_inventory_row *r) {
+ struct pfsync_state_key key;
+ memset(r,0,sizeof(*r));
+ memcpy(r->id,&s->id,8);memcpy(r->creator,&s->creatorid,4);
+ memcpy(r->ifname,s->ifname,16);r->proto=s->proto;r->direction=s->direction;
+ for(int i=0;i<2;i++) {
+  memcpy(&key,&s->key[i],sizeof(key));
+  r->family[i]=key.af==AF_INET?4:key.af==AF_INET6?6:0;
+  memcpy(r->rdomain[i],&key.rdomain,2);
+  for(int j=0;j<2;j++) {memcpy(r->address[i][j],&key.addr[j],16);memcpy(r->port[i][j],&key.port[j],2);}
+ }
+}
+// Bounded chunk: one cgo transition per256 rows, with cancellation between calls.
+static int udp_inventory_copy_batch(const struct pfsync_state *s,size_t count,struct udp_inventory_row *rows) {
+ if(count>256)return EINVAL;
+ for(size_t i=0;i<count;i++)udp_inventory_copy(&s[i],&rows[i]);
+ return 0;
+}
+static int udp_inventory_open(int *fd) {
+ struct stat st;
+ *fd=open("/dev/pf",O_RDONLY|O_CLOEXEC|O_NOFOLLOW);
+ if(*fd<0)return errno;
+ if(fstat(*fd,&st)<0){int e=errno;close(*fd);*fd=-1;return e;}
+ if(!S_ISCHR(st.st_mode)){close(*fd);*fd=-1;return ENODEV;}
+ return 0;
+}
+static int udp_inventory_count(size_t bytes,size_t *count) {
+ if(bytes>PTRDIFF_MAX || bytes%sizeof(struct pfsync_state)!=0)return EOVERFLOW;
+ *count=bytes/sizeof(struct pfsync_state);return 0;
+}
+static int udp_inventory_size(int fd,size_t *count) {
+ struct pfioc_states q;memset(&q,0,sizeof(q));
+ if(ioctl(fd,DIOCGETSTATES,&q)<0)return errno;
+ return udp_inventory_count(q.ps_len,count);
+}
+static int udp_inventory_allocate(size_t capacity,struct pfsync_state **states,void *(*allocate)(size_t,size_t)) {
+ *states=NULL;
+ if(capacity==0)return EINVAL;
+ if(capacity>SIZE_MAX/sizeof(**states) || capacity>PTRDIFF_MAX/sizeof(**states))return EOVERFLOW;
+ *states=allocate(capacity,sizeof(**states));return *states==NULL?ENOMEM:0;
+}
+static int udp_inventory_read(int fd,size_t capacity,struct pfsync_state **states,size_t *count) {
+ struct pfioc_states q;*count=0;
+ int e=udp_inventory_allocate(capacity,states,calloc);if(e)return e;
+ size_t bytes=capacity*sizeof(**states);
+ memset(&q,0,sizeof(q));q.ps_len=bytes;q.ps_states=*states;
+ if(ioctl(fd,DIOCGETSTATES,&q)<0){e=errno;goto fail;}
+ if(q.ps_len>bytes){e=EPROTO;goto fail;}
+ e=udp_inventory_count(q.ps_len,count);if(e)goto fail;
+ return 0;
+fail:free(*states);*states=NULL;return e;
+}
+// Allocation error fixture exercises the same checked allocator without memory pressure.
+static void *udp_inventory_no_memory(size_t n,size_t z){(void)n;(void)z;return NULL;}
+static int udp_inventory_allocation_fixture(size_t n){struct pfsync_state *p=NULL;return udp_inventory_allocate(n,&p,udp_inventory_no_memory);}
+static void udp_inventory_status_creator(const struct PF_KTAG(pf_status) *status,uint8_t creator[4]) {memcpy(creator,&status->hostid,4);}
+static int udp_inventory_creator(int fd,uint8_t creator[4]) {
+ struct PF_KTAG(pf_status) status;
+ memset(&status,0,sizeof(status));
+ if(ioctl(fd,DIOCGETSTATUS,&status)<0)return errno;
+ udp_inventory_status_creator(&status,creator);return 0;
+}
+static int udp_inventory_close(int fd){if(close(fd)<0)return errno;return 0;}
+*/
+import "C"
+
+import (
+	"context"
+	"encoding/binary"
+	"fmt"
+	"syscall"
+	"unsafe"
+)
+
+type nativeUDPInventorySession struct{ fd C.int }
+
+func inventoryNativeErr(code C.int) error {
+	if code == 0 {
+		return nil
+	}
+	return syscall.Errno(code)
+}
+func openNativeUDPInventory() (udpInventorySession, error) {
+	var fd C.int
+	if err := inventoryNativeErr(C.udp_inventory_open(&fd)); err != nil {
+		return nil, err
+	}
+	return &nativeUDPInventorySession{fd: fd}, nil
+}
+func (s *nativeUDPInventorySession) close() error {
+	fd := s.fd
+	s.fd = -1
+	return inventoryNativeErr(C.udp_inventory_close(fd))
+}
+func decodeNativeUDPInventoryRecord(record *C.struct_pfsync_state) udpInventoryRaw {
+	var row C.struct_udp_inventory_row
+	C.udp_inventory_copy_batch(record, 1, &row)
+	return copyNativeUDPInventoryRow(&row)
+}
+func copyNativeUDPInventoryRow(row *C.struct_udp_inventory_row) udpInventoryRaw {
+	var out udpInventoryRaw
+	for i := range out.ID {
+		out.ID[i] = byte(row.id[i])
+	}
+	for i := range out.Creator {
+		out.Creator[i] = byte(row.creator[i])
+	}
+	for i := range out.Interface {
+		out.Interface[i] = byte(row.ifname[i])
+	}
+	out.Protocol = uint8(row.proto)
+	out.Direction = uint8(row.direction)
+	for i := range out.Family {
+		out.Family[i] = uint8(row.family[i])
+		for b := range out.RDomain[i] {
+			out.RDomain[i][b] = byte(row.rdomain[i][b])
+		}
+		for j := range out.Address[i] {
+			for b := range out.Address[i][j] {
+				out.Address[i][j][b] = byte(row.address[i][j][b])
+			}
+			for b := range out.Port[i][j] {
+				out.Port[i][j][b] = byte(row.port[i][j][b])
+			}
+		}
+	}
+	return out
+}
+func (s *nativeUDPInventorySession) read(ctx context.Context, capacity int) (udpInventoryRead, error) {
+	if err := ctx.Err(); err != nil {
+		return udpInventoryRead{}, err
+	}
+	var states *C.struct_pfsync_state
+	var count C.size_t
+	if err := inventoryNativeErr(C.udp_inventory_read(s.fd, C.size_t(capacity), &states, &count)); err != nil {
+		return udpInventoryRead{}, err
+	}
+	defer C.free(unsafe.Pointer(states))
+	if err := ctx.Err(); err != nil {
+		return udpInventoryRead{}, err
+	}
+	if int(count) == capacity {
+		return udpInventoryRead{Count: capacity}, nil
+	}
+	records := unsafe.Slice(states, int(count))
+	out, err := decodeNativeUDPInventoryRecords(ctx, records)
+	if err != nil {
+		return udpInventoryRead{}, err
+	}
+	return udpInventoryRead{Rows: out, Count: len(out)}, nil
+}
+func decodeNativeUDPInventoryRecords(ctx context.Context, records []C.struct_pfsync_state) ([]udpInventoryRaw, error) {
+	if ctx == nil || len(records) > udpInventoryMaximum {
+		return nil, fmt.Errorf("invalid native conversion bounds/context")
+	}
+	if err := ctx.Err(); err != nil {
+		return nil, err
+	}
+	out := make([]udpInventoryRaw, len(records))
+	var rows [256]C.struct_udp_inventory_row
+	for start := 0; start < len(records); start += len(rows) {
+		if err := ctx.Err(); err != nil {
+			return nil, err
+		}
+		n := len(records) - start
+		if n > len(rows) {
+			n = len(rows)
+		}
+		if err := inventoryNativeErr(C.udp_inventory_copy_batch(&records[start], C.size_t(n), &rows[0])); err != nil {
+			return nil, err
+		}
+		if err := ctx.Err(); err != nil {
+			return nil, err
+		}
+		for i := 0; i < n; i++ {
+			out[start+i] = copyNativeUDPInventoryRow(&rows[i])
+		}
+	}
+	return out, nil
+}
+
+// Allows ABI fixture construction without opening PF, also used as the actual
+// native record type at the field-copy boundary.
+func newNativeUDPInventoryRecord() C.struct_pfsync_state { return C.struct_pfsync_state{} }
+func nativeUDPInventory(ctx context.Context) (udpPlanInventory, error) {
+	return runUDPInventory(ctx, udpInventoryInitial, udpInventoryMaximum, openNativeUDPInventory)
+}
+
+func (s *nativeUDPInventorySession) creator(ctx context.Context) (uint32, error) {
+	if err := ctx.Err(); err != nil {
+		return 0, err
+	}
+	var raw [4]C.uint8_t
+	if err := inventoryNativeErr(C.udp_inventory_creator(s.fd, &raw[0])); err != nil {
+		return 0, err
+	}
+	if err := ctx.Err(); err != nil {
+		return 0, err
+	}
+	bytes := [4]byte{byte(raw[0]), byte(raw[1]), byte(raw[2]), byte(raw[3])}
+	return binary.BigEndian.Uint32(bytes[:]), nil
+}
+
+// Native fixture allocation only, no device operation; conversion uses the same
+// bounded chunk function used on actual ioctl records.
+func newNativeUDPInventoryRecords(count int) []C.struct_pfsync_state {
+	if count < 0 || count > udpInventoryMaximum {
+		return nil
+	}
+	return make([]C.struct_pfsync_state, count)
+}
+func nativeUDPInventoryStatusFixture(hostid [4]byte) uint32 {
+	var status C.struct_pf_status
+	C.memcpy(unsafe.Pointer(&status.hostid), unsafe.Pointer(&hostid[0]), 4)
+	var raw [4]C.uint8_t
+	C.udp_inventory_status_creator(&status, &raw[0])
+	b := [4]byte{byte(raw[0]), byte(raw[1]), byte(raw[2]), byte(raw[3])}
+	return binary.BigEndian.Uint32(b[:])
+}
+
+func (s *nativeUDPInventorySession) size(ctx context.Context) (int, error) {
+	if err := ctx.Err(); err != nil {
+		return 0, err
+	}
+	var count C.size_t
+	if err := inventoryNativeErr(C.udp_inventory_size(s.fd, &count)); err != nil {
+		return 0, err
+	}
+	if uint64(count) > uint64(udpInventoryMaximum) {
+		return 0, fmt.Errorf("PF inventory count overflow")
+	}
+	return int(count), ctx.Err()
+}
+
+func nativeUDPInventoryAllocationFixture(n uint64) error {
+	return inventoryNativeErr(C.udp_inventory_allocation_fixture(C.size_t(n)))
+}
+func nativeUDPInventoryCountFixture(n uint64) (uint64, error) {
+	var count C.size_t
+	err := inventoryNativeErr(C.udp_inventory_count(C.size_t(n), &count))
+	return uint64(count), err
+}
