//go:build freebsd

// Package bsdproc reads a process's struct kinfo_proc on 5BSD, including the
// fields 5BSD adds after ki_sparelongs (<sys/user.h>): the audit token's
// lifetime id (ki_uniqueid) and exec generation (ki_execgen).  gopsutil's
// KinfoProc mirrors FreeBSD's layout, in which those bytes are still part of
// ki_sparelongs, so they are decoded here with a struct that mirrors 5BSD's
// tail of the structure.
package bsdproc

import (
	"bytes"
	"encoding/binary"
	"errors"
	"fmt"
	"runtime"
	"unsafe"

	"github.com/shirou/gopsutil/v4/process"
	"golang.org/x/sys/unix"
)

// tail mirrors struct kinfo_proc from ki_sparelongs to the end on 5BSD
// (LP64): long ki_sparelongs[4]; then ki_rdom, ki_r_uniqueid, ki_r_execgen,
// ki_uniqueid, ki_execgen, ki_imageid, ki_coalition, ki_rcoalition; then
// ki_sflag and ki_tdflags.
type tail struct {
	Sparelongs [4]int64
	Rdom       uint64
	RUniqueid  uint64
	RExecgen   uint64
	Uniqueid   uint64
	Execgen    uint64
	Imageid    uint64
	Coalition  uint64
	RCoalition uint64
	Sflag      int64
	Tdflags    int64
}

// tailOffset is where the 5BSD tail starts: FreeBSD's ki_sparelongs.
const tailOffset = unsafe.Offsetof(process.KinfoProc{}.Sparelongs)

// Refuse to build unless the 5BSD tail ends exactly where gopsutil's
// KinfoProc (FreeBSD's layout, same size) ends.
var (
	_ [tailOffset + unsafe.Sizeof(tail{}) - unsafe.Sizeof(process.KinfoProc{})]byte
	_ [unsafe.Sizeof(process.KinfoProc{}) - tailOffset - unsafe.Sizeof(tail{})]byte
)

// Proc is a process's kinfo_proc with 5BSD's audit token fields.
type Proc struct {
	process.KinfoProc

	// Uniqueid is the audit token's lifetime id: never reused while the
	// system runs, unlike a PID.
	Uniqueid uint64
	// Execgen is the audit token's exec generation: it changes at every
	// successful execve(2), while the PID and start time stay the same.
	Execgen uint64
}

// Read returns the kinfo_proc of pid (sysctl kern.proc.pid.<pid>).  It fails
// if the kernel reports no audit token (a kernel without 5BSD's fields), so
// callers that rely on Uniqueid and Execgen fail closed.
func Read(pid int32) (*Proc, error) {
	buf, err := readRaw(pid)
	if err != nil {
		return nil, err
	}
	return decode(buf, pid)
}

func readRaw(pid int32) ([]byte, error) {
	buf, err := unix.SysctlRaw("kern.proc.pid", int(pid))
	if err != nil {
		return nil, fmt.Errorf("could not read process %d: %w", pid, err)
	}
	return buf, nil
}

func decode(buf []byte, pid int32) (*Proc, error) {
	var p Proc
	if len(buf) != binary.Size(p.KinfoProc) {
		return nil, fmt.Errorf("unexpected kinfo_proc size %d for process %d", len(buf), pid)
	}
	if err := binary.Read(bytes.NewReader(buf), binary.NativeEndian, &p.KinfoProc); err != nil {
		return nil, fmt.Errorf("could not decode process %d: %w", pid, err)
	}
	if int(p.Structsize) != len(buf) || p.Pid != pid {
		return nil, fmt.Errorf("unexpected kinfo_proc for process %d", pid)
	}
	var t tail
	if err := binary.Read(bytes.NewReader(buf[tailOffset:]), binary.NativeEndian, &t); err != nil {
		return nil, fmt.Errorf("could not decode process %d: %w", pid, err)
	}
	if t.Uniqueid == 0 {
		return nil, fmt.Errorf("kinfo_proc of process %d carries no audit token (ki_uniqueid is 0)", pid)
	}
	p.Uniqueid, p.Execgen = t.Uniqueid, t.Execgen
	return &p, nil
}

// maxJailName is MAXHOSTNAMELEN, the size of a jail name with its NUL.
const maxJailName = 256

// JailName returns the name of jail jid as this process sees it
// (jail_get(2) "name": relative to this process's own jail).
func JailName(jid int32) (string, error) {
	if jid <= 0 {
		return "", errors.New("no jail name for jid 0 (the host)")
	}
	keyJid := []byte("jid\x00")
	keyName := []byte("name\x00")
	name := make([]byte, maxJailName)
	iov := make([]unix.Iovec, 4)
	for i, b := range [][]byte{keyJid, unsafe.Slice((*byte)(unsafe.Pointer(&jid)), unsafe.Sizeof(jid)), keyName, name} {
		iov[i].Base = &b[0]
		iov[i].SetLen(len(b))
	}
	_, _, errno := unix.Syscall(unix.SYS_JAIL_GET, uintptr(unsafe.Pointer(&iov[0])), uintptr(len(iov)), 0)
	runtime.KeepAlive(keyJid)
	runtime.KeepAlive(keyName)
	runtime.KeepAlive(&jid)
	if errno != 0 {
		return "", fmt.Errorf("jail_get(jid %d): %w", jid, errno)
	}
	n := bytes.IndexByte(name, 0)
	if n <= 0 {
		return "", fmt.Errorf("jail_get(jid %d) returned no name", jid)
	}
	return string(name[:n]), nil
}
