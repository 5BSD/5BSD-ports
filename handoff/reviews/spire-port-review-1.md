# Review 1: security/spire port (SPIRE 1.15.4), post-merge code review

Reviewer: independent code review, 2026-12-23. Review only; nothing was
edited, built or run.

Target: 5BSD-ports main at 13fcbbe3c7e (worktree /usr/obj/5BSD-ports-spire,
branch security/spire-parity, same commit). Commits 53c964413a9 (parity) and
13fcbbe3c7e (hardening) above b9238c42ccf.

## Verdict

READY (post-merge). No High or Medium finding. The code fails closed on every
path I traced, and the security claims in pkg-message are true of the code.

There are 13 Low findings. Fix them on one follow-up branch of 5BSD-ports.
L1-L4 are wrong or unchecked statements in the packaged README.5BSD and the
commit records, so fix those first. Under the project rule (report only
checks actually performed), they should not stay in a shipped document.

## Scope read

- Port: Makefile, pkg-plist, pkg-descr, distinfo, README.5BSD, every
  files/patch-*, every file under files/src, files/spire_agent.in,
  files/spire_server.in, files/pkg-message.in, both config samples, and the
  UIDs/GIDs and top-level README.5BSD hunks of both commits.
- Upstream for comparison: /usr/obj/5BSD-spire-parity-work/src. It has no
  .git, but CHANGELOG.md heads "[1.15.4] - 2026-10-15" and version.go has
  Base = "1.15.4". It is the patched tree (it has *.orig files), so
  upstream behaviour was read from the .orig files and the unpatched files.
  There was no built tree under wrk/.
- Upstream files read: peertracker (listener, listener_posix, uds,
  uds_bsd, tracker_bsd), agent/endpoints/peertracker.go and middleware.go,
  the unix attestor unix_posix.go, agent/broker/endpoints*.go, the upstream
  Makefile ldflags, and the vendored gopsutil process_freebsd.go and x/sys
  Xucred.
- Ports framework: Mk/Uses/go.mk (fetch, extract, build, CGO, ldflags).
- Kernel sources, read only, in /usr/src: fill_kinfo_proc (kern_proc.c
  1120-1175), cru2x (kern_prot.c 3126), proc_get_binpath and
  KERN_PROC_PATHNAME (kern_proc.c 2112-2190), vn_fullpath_hardlink,
  trace_ctl (kern_procctl.c 730), the kinfo_proc tail in sys/user.h, the
  P2_NOTRACE checks (kern_prot.c 2623/2757, kern_ucoredump.c 255, ktrace,
  fasttrap, hwpmc), daemon(8) daemon.c, and /etc/rc.subr limits/env.
- Design inputs: "SPIRE improvements.md" section "2026-12-20: parity port";
  spire-port-native-security-review.md (F1-F7, R1-R5, R-CAP-1, R-BR-1/2,
  R-RC-1, R7, B1-B4); the four 5bsd-issues files the brief names.
- Evidence: runs SP-G2 and SP-G4 (serial.log, results.txt, progress.txt),
  logs/SP-G2.log and logs/SP-G4.out (both VM_CLEAN), guest/guest-spire.sh,
  probe-src/f1.go. I compared the SP-G4 package (spire-1.15.4_1.pkg): its
  rc.d/spire_agent is the same as the committed one after substitution.
  Its README.5BSD differs only in the Qualification section, as the
  commit says. Its +MANIFEST users, groups, scripts and messages match the
  Makefile.

## What was checked and found correct

Peer identity (uds_freebsd.go, tracker_bsd_check_freebsd.go):
- LOCAL_PEERCRED is read with x/sys GetsockoptXucred. A compile-time check
  ties unix.Xucred to SizeofXucred (0x58 on amd64).
- The checks refuse: version != XUCRED_VERSION, Ngroups outside 1..16,
  and cr_pid <= 0.
- cr_pid is read at the union start in the trailing pointer slot. That is
  correct on both endiannesses.
- GID is Groups[0], which is cr_gid (cru2x).
- The snapshot is taken in NewWatcher, right after accept. It holds
  ki_start, ki_uniqueid, ki_execgen and ki_jid.
- IsAlive refuses on any change of those, a zombie, a uid change, or a
  change in the group list (effective GID first). Both lists come from the
  kernel, truncated to 16 in the same way (kern_proc.c 1150-1158,
  kern_prot.c 3140).
- Every error path returns an error. Listener.Accept then closes the
  connection, and the attestor returns a gRPC error.
- bsdproc.decode checks the buffer length, Structsize, Pid and a nonzero
  ki_uniqueid. Its tail struct matches sys/user.h 219-232 on LP64. A
  compile-time check ties it to gopsutil's KinfoProc size.

Attestor (process_freebsd.go):
- Exe() re-reads kinfo after KERN_PROC_PATHNAME and refuses a changed
  uniqueid or execgen.
- getNamespacedPath calls Exe() again, so the hash path is checked twice.
  IsAlive later catches any exec after that point.
- KERN_PROC_PATHNAME rechecks that the name still resolves to the text
  vnode and otherwise falls back to vn_fullpath (kern_proc.c 2157-2177).
  So a rename over the binary after exec gives no stale name.
- Paths are relative to the agent's root, so a chrooted caller's path and
  sha256 name the real host file.
- jailed_callers: the default is refuse. "qualify" returns only the jail
  selectors. An unknown value is refused at Configure and again at Attest.
- jail_uid:<name>:<uid> cannot be ambiguous, because the uid is last and
  numeric.
- Groups() drops ki_groups[0], the egid.
- HOST_PROC is refused at Configure.

gopsutil Gids() patch:
- Groups[0] is ki_groups[0] = cr_gid (kern_proc.c 1156). The patch is
  correct and as small as possible.

Hardening (bsdharden_freebsd.go):
- procctl is called with P_PID and getpid. It sets the per-process flags
  P2_NOTRACE and no_new_privs, so every thread is covered.
- A process already ptraced or ktraced at init gets EBUSY from trace_ctl
  (kern_procctl.c 745), and the program exits. A tracer that attaches in
  the exec-to-init window cannot keep the daemon running traced.
- init() runs in package main: after the runtime and the dependency inits,
  before main. README says "Go init, before main", which is accurate.
- SPIRE_5BSD_ALLOW_TRACE is read with os.Getenv. Only whoever builds the
  daemon's environment can set it: root, through rc.conf ${name}_env.
  service(8) clears the caller's environment.

Listener (listener_limit_freebsd.go, the listener patches):
- The rights match R-CAP-1.
- cap_fcntls_limit is set to GETFL|SETFL.
- The Boundary states are set with cap_xfer_limit, cap_clofork_limit and
  cap_cloexec_limit.
- A failure on the listener closes it. Go's ListenUnix listener unlinks its
  path on Close, so no unprotected socket stays published.
- A failure on an accepted socket closes that connection.
- The accept4 socket is already SOCK_CLOEXEC, so the short time before the
  lock does not matter.

rc.d:
- daemon(8) keeps root in the supervisor and drops privilege only in the
  child (daemon.c 414-428), so the comment is right.
- -R restart is disabled on SIGTERM (daemon.c 530-540), so rc.subr stop
  works. SP-G4 shows the stop and no processes left.
- Re-applying "limits -c 0" after daemon's setusercontext(LOGIN_SETALL) is
  needed, and it is done.
- The chown -R of a root-owned /var/db/spire/agent is safe. /var/db/spire
  is root 0755, the old directory is root 0700, and chown -R does not
  follow symlinks by default.

Build:
- go.mk fetches the module zip plus `go mod download all` (checked by
  go.sum in the verified zip). At extract it vendors from the module cache,
  and it builds with GOPROXY=off and -mod=vendor. So the build needs no
  network after fetch.
- files/src is copied in post-patch, after tidy. The new files import only
  modules that are already dependencies (x/sys, gopsutil, testify, grpc).
- CGO_ENABLED=1 (go.mk 159). The ldflags are '-s -w -X
  ...version.gittag=1.15.4', as upstream's release Makefile has.
- tpm_devid leaves cleanly: catalog patch plus the nodeattestor_freebsd.go
  / _platform.go split. Nothing else imports it in the agent.

## Findings

### High

None.

### Medium

None.

### Low

**L1. The evidence count for SP-G2 is wrong in the shipped README and the
records.**
- README.5BSD:322-323 says "The 32 checks of the parity run SP-G2 all pass
  again". Commit 53c964413a9 says "32 PASS 0 FAIL", and "SPIRE
  improvements.md" (parity section) says "passed 32/32".
- SP-G2's results.txt has 27 PASS, 0 FAIL and 4 NOTE (serial.log: 27
  SPIRE_PASS lines).
- SP-G4's 51 PASS are those 27, plus the selector-log line (a NOTE in
  SP-G2), plus 23 new checks.

Fix: say 27 in README.5BSD and the Desktop record. The commit message cannot
be changed; record the correction in the follow-up commit.

**L2. False statement about the escape hatch in set-id processes.**
- README.5BSD:77-79 and bsdharden_freebsd.go:20-22 say the Go runtime
  ignores the environment of a set-id process, and so ignores
  SPIRE_5BSD_ALLOW_TRACE.
- Go does not do that. Its set-id handling (CVE-2023-29403) covers the
  standard descriptors and GOTRACEBACK, not os.Getenv.
- It has no effect today, because neither binary is set-id. It came from
  the design review's R2 text.

Fix: delete the sentence in both places. Say who can set the variable: root,
with `spire_agent_env="SPIRE_5BSD_ALLOW_TRACE=1"` in rc.conf, or a user
running the CLI as themselves. If a set-id case ever matters, check
issetugid(2) in Init.

**L3. README claims protections that were not checked, without saying so.**
- README.5BSD:67-75 lists these refused views: ptrace, ktrace, procstat
  -e/-f/-k, truss, gcore, new DTrace pid probes and hwpmc. SP-G4 checked
  only procstat -e, procstat -f and truss -p as the same uid, and root's
  procstat. The others are true by source reading (kern_ktrace.c 1540,
  fasttrap.c 2273, hwpmc_mod.c 3746, kern_prot.c 2623/2757), but they were
  not run.
- README.5BSD:262-264 says every accepted connection is locked against
  transfer and closed at fork and at exec. The code does lock all three
  (listener_limit_freebsd.go:79-81). The evidence covers the listener's
  "nll" states (SP-G4 awk on procstat -C) and no-transfer on an accepted
  socket (TestListenerLimits). The accepted socket's close-on-fork and
  close-on-exec locks are not checked anywhere.
- README.5BSD:165-186 gives three deployment patterns. Only the read-only
  nullfs pattern ran (E5). The per-jail agent (`pkg -j` install, "It needs
  no root") and the jailed server were not run.

Fix: mark these as "by source reading, not run" or "not qualified". Better
still, add the checks: cap_cloexec_get/cap_clofork_get on the accepted
socket in TestListenerLimits, and a ktrace -p refusal in the guest script.

**L4. The connect-to-accept residual is described as less reliable than it
is.**
- README.5BSD:138-141 says the attack "still works, less reliably". The
  Qualification section cites 0/20 and 1/20.
- That holds for a naive racer only. The agent accepts serially. Each
  accept costs getsockopt, three Boundary calls, a sysctl and a kevent
  registration (Listener.Accept, NewWatcher). An attacker can first queue
  many connections ahead of its own (Go listens with the full
  kern.ipc.soacceptqueue backlog), so the window is long enough for the
  exec almost every time.
- This is reasoning from the code. It was not shown in a guest.
- The main guidance stays right: README.5BSD:21-24 and pkg-message say the
  attack succeeds and tell the admin to pair the selector with a uid.

Fix: say the attacker can widen the window, for example by queuing
connections, so path/sha256-only entries must be treated as claimable. Keep
0/20 as the naive-race figure only.

**L5. A code comment overclaims what the sha256 describes. The hash is by
name (parity with upstream).**
- process_freebsd.go:50-53 says the path and its sha256 "describe the image
  the process ran when it was attested".
- The sha256 is computed later, by util.GetSHA256Digest(path), which opens
  the name. Between the last Exe() check and that open, a process that
  controls the binary's directory can rename another file over the name.
  It then gets the hash of that file while running its own code. This
  needs read access to the target file and a tight, retryable race.
- This gives nothing beyond what README already concedes: sha256-only
  entries are claimable, and uid N entries are claimable by uid N.
  README.5BSD:119-120 states the by-name hashing honestly.

Fix: correct the comment. Optional hardening beyond parity:
1. open the path and fstat the descriptor;
2. require (st_dev, st_ino) to equal the text vnode from KERN_PROC_FILEDESC
   (the KF_FD_TYPE_TEXT entry's kf_file_fsid/kf_file_fileid), or from the
   first text kinfo_vmentry;
3. hash from that descriptor.

FreeBSD refuses writes to a running text vnode (ETXTBSY), so this would hash
the running image.

**L6. A non-root server makes its admin socket unusable with
see_other_uids=0.**
- The new caller check runs bsdproc.Read in NewWatcher for every accepted
  connection on every peertracker listener, the server's admin socket
  included. Upstream's kevent registration already needed p_cansee.
- With security.bsd.see_other_uids=0, the spire server cannot see root's
  processes, so the root CLI is refused at accept.
- README.5BSD:58-59 mentions see_other_uids=0 only for the agent.

Fix: one sentence in README.5BSD and pkg-message. With see_other_uids=0,
run the CLI as spire, or run the server as root.

**L7. The agentJail comment and message are misleading.**
- fill_kinfo_proc reports ki_jid as 0 for a process in the reader's own
  prison (kern_proc.c 1163-1167). So agentJail() (process_freebsd.go:90-97)
  is always 0, also for a jailed agent, and the refusal message
  (:127-128) prints "the agent's jail 0".
- The behaviour is right: jid != 0 means another jail.

Fix: say so in the comment. Print the agent's jail name (or "this jail")
instead of 0. Optionally, drop the cached self-read; sync.OnceValues also
caches a first error for the life of the agent, which fails closed.

**L8. The rc.d refusal of user spire checks the name only.**
- spire_agent.in:67-69 refuses spire_agent_user="spire", but not
  spire_agent_user="809" or another name with uid 809.
- daemon(8) -u takes the name through getpwnam, so a numeric value fails
  there anyway. A second passwd name with uid 809 would get through.

Fix: compare uids: `[ "$(id -u "${_runas}")" = "$(id -u %%SPIRE_USER%%)" ]`.

**L9. A test accommodation sits in production code.**
- listener_limit_freebsd.go:59-63 skips every limit when SyscallConn
  returns EINVAL. That happens only for a zero UnixListener, which
  upstream's tests build. No real listener reaches it, but it is a silent
  skip of a security limit.

Fix: keep it, but log at Warn. Or give the test its own NewUnixListener that
returns a real listener.

**L10. The experimental broker endpoint is not covered and not mentioned.**
- pkg/agent/broker/endpoints_posix.go:21 (upstream) uses net.ListenUnix
  directly. It is off by default and authenticated by mTLS. It gets neither
  the rights limits nor the Boundary states.
- PID references from a broker reach the unix attestor without the accept
  snapshot.

Fix: one line in README.5BSD ("The agent's own descriptors"). Either list
`experimental.broker` as unqualified on 5BSD, or limit it the same way.

**L11. pkg-message tells the user to copy samples that pkg already copied.**
- pkg-message.in:4-5 says to copy the samples. pkg-plist's @sample already
  creates agent.conf and server.conf (see the +MANIFEST post-install Lua).

Fix: "Edit agent.conf and server.conf in %%ETCDIR%% (created from the
samples)".

**L12. daemon -R restarts forever on a persistent failure.**
- If the config is bad, or procctl returns EBUSY under an inherited
  ktrace -i, daemon(8) restarts every 5 s forever and fills syslog. That is
  stock daemon(8) behaviour.

Fix: document it in README.5BSD under "Debugging, cores and restart", or
cap it with daemon's restart-count option if the base daemon(8) has one.

**L13. Records and housekeeping (no runtime effect).**
- uid/gid 809 and 810 take slots that FreeBSD's UIDs/GIDs still list as
  free (freebsd/main at the last fetch). A later upstream sync can collide.
  Note it where 5BSD keeps its local allocations.
- The 32-bit layouts fail the bsdproc compile-time size check, so the build
  breaks cleanly on i386/armv7. ONLY_FOR_ARCHS (64-bit) would say so up
  front.
- "SPIRE improvements.md" still says the branch is "not pushed". It is on
  main.

## Claims in README.5BSD and pkg-message, checked

| Claim | Status |
|---|---|
| LOCAL_PEERCRED, version/group/pid checks (README 101-107) | True (uds_freebsd.go:36-56) |
| Snapshot of start, uniqueid, execgen, jid at accept; closed on a kernel without the token (108-115) | True (tracker_bsd_check_freebsd.go:52-69, bsdproc 97-99) |
| Path refused after an exec during attestation; sha256 of the file at the path, as upstream (116-122) | True (process_freebsd.go:54-70; upstream unix_posix.go getNamespacedPath) |
| IsAlive refusal list (123-127) | True (matchCaller) |
| Exec after accept refused; PID reuse after accept refused exactly (132-136) | True; F1b/F1c in SP-G4 |
| Residual "less reliably" (138-141) | Understated: L4 |
| Jails: refuse default, qualify selectors, nested names (148-163) | True; E5 in SP-G4 (the nested-name form not run) |
| Deployment patterns (165-186) | Only the nullfs pattern was run: L3 |
| Agent needs no privilege; 0500 binary fails closed; see_other_uids=0 fails closed (47-62) | True; E3 in SP-G4. Server CLI side: L6 |
| Trace/core refusals (67-75) | True in source; only part was run: L3 |
| Escape hatch ignored in set-id processes (77-79) | False: L2 |
| No PROC_GRANTCORE_CTL (80-81) | True (no call in the port) |
| limits -c 0, daemon -R, pid files (82-87) | True (rc.d; daemon.c); E4 and R-RC-1 in SP-G4 |
| Root not stopped (89-92) | True. Local node trust is kept separate from compromised root, and there is no verified-boot claim |
| Listener rights and Boundary states (258-267) | Code true; accepted-socket fork/exec locks not checked: L3 |
| 15 supplementary groups, sorted, later groups never match (276-279) | True (kern_proc.c 1150-1158) |
| gopsutil Gids fix (281-283) | True |
| HOST_PROC refused; tpm_devid out (287-291) | True |
| "The 32 checks of SP-G2" (322-323) | Wrong count: L1 (27) |
| Qualification bullets (325-356) | Match SP-G4 results.txt line for line |
| pkg-message security bullets | True. Copy-samples wording: L11 |

## Not done

- No build, no go vet, no guest run.
- The connect-queue widening in L4 and the rename race in L5 were not
  shown; they come from reading the code.
- I did not check the docker, k8s or systemd attestors, the server's
  network API, or the vendored dependency tree beyond gopsutil and the
  x/sys Xucred layout.

## Re-check: security/spire-r1 c2ef8f8992e and 19b05e083c6

Date: 2026-12-24. Reviewer: independent code review, diff re-check only, in
`/usr/obj/5BSD-ports-spire-r1`. Read: both commits in full, the patched
upstream sources under
`/usr/obj/5BSD-spire-parity-work/r1/wrk/.../spire@v1.15.4/pkg/common/peertracker`
(`listener.go`, `listener_posix.go`, `listener_test.go`), the port's
`listener_limit_freebsd.go`, `process_freebsd.go`, the guest script
`/usr/obj/5BSD-spire-parity-work/guest/guest-spire.sh:251-261`,
`/usr/src/sys/kern/syscalls.master:3526-3543`, `/usr/src/sys/sys/capsicum.h:53-86`,
Go 1.26 `runtime/signal_freebsd.go`, and `r1/compile.log`. Nothing was built,
run or started in a guest.

### c2ef8f8992e (L1-L8, L10-L13)

All checked against the diff; each matches the review's fix:
- L1 27 PASS / 4 NOTE; L2 who can set SPIRE_5BSD_ALLOW_TRACE (README and the
  bsdharden comment); L3 not-run protections and patterns marked; L4
  "treat path/sha256-only entries as claimable", 0/20 kept as the naive-race
  figure; L5 comment now says the sha256 is by name; L6 server/CLI sentence
  in README and pkg-message; L7 comment and message ("the agent's own
  jail"; `own` is still used for the comparison, so it compiles); L8 uid
  comparison in `spire_agent.in:67`; L10 broker unqualified; L11
  pkg-message; L12 daemon -R loop documented; L13 ONLY_FOR_ARCHS
  (aarch64 amd64 riscv64, "only amd64 is tested").
- Nit (L8): if neither `${_runas}` nor `%%SPIRE_USER%%` resolves, both
  `id -u` calls print to stderr and compare empty == empty, so the refusal
  fires with a message about the server's keys. A missing agent user alone
  passes the check and daemon(8) then fails on getpwnam. Harmless; an
  explicit `id -u "${_runas}" >/dev/null || err 1 "no such user"` first would
  give the right message.

### 19b05e083c6 (L9 and the descriptor-state test)

**L9: fixed correctly.** `limitListener()` now returns
`errListenerNoDescriptor` for a zero `UnixListener` (`SyscallConn` returns
EINVAL only when `l.fd == nil`), and `listenUnix` logs it at Warn and keeps
the listener; any other failure still closes and refuses. `Log` is never nil
there: `ListenUnix` installs a no-op logger when the factory has none
(listener_posix.go:20-22), which is how upstream's
`TestAcceptFailsWhenUnderlyingAcceptFails` (listener_test.go:136-147) builds
it, and that test inspects no log entries, so it is unaffected. The
non-FreeBSD stub defines the sentinel so `listener_posix.go` builds on every
POSIX target; it is never returned there. New pin
`TestLimitListenerReportsNoDescriptor`. Nit: the warning names no address;
`laddr` is in scope and would make the log line actionable.

**TestDescriptorStatesLocked: correct.**
- Numbers and ABI: 1032/1033/1034 are `cap_xfer_get`, `cap_cloexec_get`,
  `cap_clofork_get(int fd, int *statep)`; `CAP_XFER_NONE` = 2,
  `CAP_CLOEXEC_LOCKED` = 1, `CAP_CLOFORK_LOCKED` = 1. An `int32` out-value
  matches `int`.
- The skip works on an older kernel: an unknown syscall posts SIGSYS
  (`kern.signosys`=1, kern_sig.c:3897-3899) and returns ENOSYS; Go 1.26
  installs SIGSYS as `_SigNotify` on FreeBSD (signal_freebsd.go:20, Go issue
  15204), so the process is not killed and the test skips with a message.
- It reads the real objects: the listener behind `Listener.l` and the
  accepted `*net.UnixConn` inside the `*Conn` that `Accept()` returned after
  `limitAcceptedConn()`. The calls run inside `RawConn.Control`, so the fd
  cannot be closed under them. On a regression (a state not set) the
  `require.Equal` fails at the named getter and object.
- This closes review 1's L3 test gap for the accepted socket's
  close-on-fork and close-on-exec locks once it runs in a guest; README
  (285) says it has not yet.

**L3 guest check (optional part): sound.** `guest-spire.sh:251-261` runs
`ktrace -p` and `procstat -k` as `spireagent` against the agent, the same
uid. Both would succeed for a same-uid caller without `PROC_TRACE_CTL`
(both need only `p_candebug`), so the check discriminates; the script
undoes a trace that unexpectedly started. Not run yet, as README says.

**L5 (text-vnode check) not done: the reason is right, but it is recorded
only in the commit message.** `kern.proc.filedesc` and `kern.proc.vmmap` go
through `pget(PGET_WANTREAD)`, which includes `PGET_CANDEBUG`
(sys/proc.h:1336), so an unprivileged agent could not read another uid's
text vnode identity; the hardening would need a root agent. Low: add one
sentence to README.5BSD near item 3 ("sha256 hashes the file at that path")
saying the rename race is accepted and why, so the next reviewer does not
re-raise it.

### Verdict

c2ef8f8992e and 19b05e083c6: **READY at code review.** All 13 Lows of
review 1 are fixed or answered (L5 by reasoned decision; record it in the
README). Evidence owed, unchanged in kind: the port built at PORTREVISION 2
from 19b05e083c6, `TestDescriptorStatesLocked` and
`TestLimitListenerReportsNoDescriptor` run in a guest with the 1032-1034
getters (not skipped: a skip there is not a pass), and the guest script's new
E4 same-uid ktrace/procstat -k check run (SP-G5 or equivalent).
