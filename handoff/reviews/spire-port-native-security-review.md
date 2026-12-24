# Review: the SPIRE port and 5BSD's native security mechanisms

Date: 2026-12-20. Reviewer: staff-level security review (Claude), read-only.
Nothing was built, installed or run, on the host or in a guest. Experiments
are proposed in section 6.

- **Port:** security/spire, SPIRE 1.15.4 at upstream parity, 5BSD-ports main
  53c964413a9, read in `/usr/obj/5BSD-ports-spire/security/spire`.
- **Evidence:** `/usr/obj/5BSD-spire-parity-work/runs/SP-G2`, 32/32, VM_CLEAN.
  It has no adversarial same-uid case.
- **Base:** dev acd963c3153, read with `git -C /usr/src show acd963c3153:<path>`;
  manuals read in the working tree.
- **Owner focus:** "how we can better use 5BSD's native security mechanisms.
  Isolations, protections, capsicum, and the MAC descriptor close, fork, exec,
  no send to make it better."
- **Out of scope:** the parked design `spire-workload-identity.md`. It is not
  re-proposed. Section 3.8 names the one slice of it that stands alone.

**Not claimed.** Nothing here is verified boot or bundle signing, and nothing
here protects against a compromised root or kernel. Where a recommendation
stops root, it says so. Otherwise assume it doesn't.

---

## 0. Summary

The port is a careful parity port. The largest gains are cheap:

1. **Take root away from the agent.** Today a root process parses gRPC from
   every local user. It needs no privilege for attestation on a default 5BSD
   host.
2. **Turn off debugging and cores in-process.** One procctl call at start.
3. **Correct one documented limit.** Getting another binary's path and sha256
   selectors needs no PID race: a same-uid fork-then-exec does it every time.
4. **Use the audit-token fields that `kinfo_proc` already carries.** That
   narrows the same trick, and it makes jail-aware refusal possible.

Several of the mechanisms the owner named fit badly:

- **Capability mode** can't hold the agent or the server.
- **Boundary rights** (`cap_xfer_limit`, `cap_cloexec_limit`,
  `cap_clofork_limit`) can't close the inherited-socket gap. That gap is on
  the client's descriptor, which the agent never holds.
- **A SwitchBoard daemon unit** is impossible for a third-party Go daemon
  today: an application bundle is always born in capability mode.

The good fit on the capability plane is an **exec-only application entry**.
It gives a kernel image pin, secure exec and no cores, without a launch
change. It should wait for one base fix: a single bad Apps entry aborts
SwitchBoard at boot.

---

## 1. Threat model used for this review

**Assets:**

- the server's CA and JWT signing keys (`/var/db/spire/server/keys.json`);
- the agent's node SVID key and the cached workload SVIDs (agent memory and
  `/var/db/spire/agent`);
- the agent's matching decision.

**Adversaries:**

- **A1.** A local user of another uid.
- **A2.** A local process of the same uid as a registered workload, running
  other code.
- **A3.** Root of a jail that can reach the agent's socket.
- **A4.** An attacker with code execution in the agent or server, through the
  Workload API or the server's network API.
- **A5.** Root tooling and operators by mistake (cores, procstat, ktrace),
  not root as an adversary.

**Trusted:** the kernel, root in prison0, SwitchBoard and Capsule.

---

## 2. Findings about the port as shipped

### F1. Path and sha256 selectors can be claimed without a race (doc error, High)

`README.5BSD` ("Limits") and `pkg-message` say that obtaining someone else's
`unix:path`/`unix:sha256` selectors needs a PID race. A deterministic route
exists. It works the same on upstream Linux.

1. Process P, run by the attacker as uid A, connects to the Workload API.
2. P forks child C. C inherits the connected socket.
3. P writes the gRPC request, then execs a registered binary B. B is not
   set-uid. P could also leave the request for C to write.
4. The agent attests PID P and reads the path and the sha256 of B.
5. The port's caller check passes (`tracker_bsd_check_freebsd.go`
   `matchCaller`):
   - execve(2) keeps the PID and the start time;
   - B is not set-id, so the uid and groups don't change;
   - NOTE_EXIT does not fire on exec.
6. C reads B's SVID from the shared socket.

**Consequence.** An entry made only of `unix:sha256:X` or `unix:path:/p` can
be claimed by anyone who can execute that binary. An entry that also carries
`unix:uid:N` can be claimed by any process running as uid N.

**Safe case.** A set-uid B changes the uid, so the check refuses it.

**Fix in docs (R3)**, and narrowed in code (R4).

### F2. The agent is root and parses untrusted input from every local user (High)

- The Workload API socket is mode 0777 (`pkg/agent/endpoints/endpoints_posix.go:30`).
- The directory `public/` is mode 0755.
- `rc.d/spire_agent` runs the agent as `root:wheel`.

So any parser or logic bug in grpc-go, protobuf or SPIRE's handlers reached by
an A1 caller becomes root (A4). Section 3.9 shows the agent needs no
privilege for what it does on a default 5BSD host. Fixed by R1.

### F3. A third-party daemon cannot be a SwitchBoard daemon unit today (constraint)

`usr.sbin/switchboard/execute.c:906-921` clears `ambient` for any bundle that
is not under `/Capabilities/System`. Every Apps daemon unit then takes the
born-in-capability-mode path: `cap_enter()` followed by
`fexecve(tgtfd, ...)`, at `execute.c:860-865`.

SPIRE can't run that way:

- it opens every file by absolute path;
- it reads `kern.proc.pid.*`, which is not `CTLFLAG_CAPRD`
  (`kern_proc.c:3003`);
- it dials the server with connect(2) and redials on every reconnect;
- the server's sqlite opens its database, journal and shm files by path.

`protocol = "unix"` is also limited to system ambient units
(`execute.c:923-933`). rc.d adoption only names `/etc/rc.d` services
(`rc_adopt.conf`). Section 3.3 covers what does work.

### F4. One invalid exec-only Apps entry makes SwitchBoard refuse the boot (base, High for R6)

`svc_authority_applications_sync()` (`authority.c:556-610`) validates every
exec-only entry in one pass. It jumps to `invalid` for any one failure, and
the whole update fails. The failures include:

- an image that is not root-owned;
- an image that is group- or other-writable;
- an image with no execute bit;
- two entries sharing an inode or a label.

At startup `switchboard.c:713-716` treats that failure as fatal: "application
catalogue init failed — aborting", then return 1. Under capsule-pid1 that is a
failed boot, which enters single-user. At runtime, by contrast, a failure only
logs LOG_ERR.

So a port shipping an exec-only entry (R6) can make a host unbootable with one
packaging mistake, or one hard link that duplicates another entry's inode.
This is base work (B1). It should be recorded as an issue before any port
ships an Apps bundle.

### F5. Boundary rights live on the descriptor entry, not on the file (constraint)

The states are fields of `struct filedescent`: `fde_xfer_state`,
`fde_cloexec_state` and `fde_clofork_state` (`sys/sys/filedesc.h:59-63`).

- dup(2), fork(2) and transfers copy them (`filedesc.h:102-106`).
- `kern_accept4` gives a new entry the defaults (`uipc_syscalls.c:645-668`).
- Only the capability rights are inherited from the listener (rights(4)).

So nothing the agent sets on its accepted end, or on its listener, constrains
the client's end. The documented gap ("any process that inherits or is passed
a connected Workload API socket receives the SVIDs") is a property of the
client's descriptor. Section 3.2 has the analysis.

### F6. No restart supervision (Low)

`rc.d` uses `daemon -f -u -p` without `-r`/`-R`. A crashed agent stays down,
and its workloads keep their SVIDs only until expiry.

### F7. Debugging and cores are at stock defaults (Medium)

Nothing disables tracing or cores:

- `kern.sugid_coredump` doesn't apply, because neither process is set-id.
- A Go crash with `GOTRACEBACK=crash`, or any signal-induced core, writes the
  heap. That heap holds the private keys.
- A same-uid process can ptrace the server: anything else that runs as
  `spire`, such as an operator running the `spire-server` CLI as that user.

Fixed by R2.

---

## 3. Mechanism by mechanism

Each recommendation gives what it protects against, how, the cost and risk,
whether it is port or base work, and a priority:

- **P1:** do now;
- **P2:** next;
- **P3:** optional, or later.

### 3.1 Capsicum: capability mode and rights limits

**Verdict.** Capability mode for the agent or the server is not feasible as a
port change, and it would be a large upstream re-architecture.

The Go runtime itself is not the obstacle. With its own files and descriptors
opened first, it runs in capability mode: netpoll is kqueue, and mmap, threads
and signals are allowed. The obstacles are SPIRE and its plugins:

| Need | Capability-mode status |
|---|---|
| Unix attestor: `sysctl kern.proc.pid.<pid>`, `KERN_PROC_PATHNAME` | Refused: not CAPRD (`kern_proc.c:3003`, `:2206`) |
| sha256 of `/usr/local/bin/x` | Needs a root dirfd and relative lookups. Absolute symlink targets are refused (ENOTCAPABLE). |
| `os/user` lookups, config, trust bundle, `data_dir` writes | Absolute paths throughout SPIRE |
| Agent to server dial and redial; federation, upstream authority and node-attestor HTTP on the server | connect(2) refused |
| sqlite (go-sqlite3, cgo) | Opens database, journal and shm files by path |
| External plugins (go-plugin) | execve refused (fexecve only) |

**A split design was considered and is not recommended for the port.** In it,
a capability-mode child would parse Workload API requests while a privileged
parent attested and signed. That is an upstream-sized change to the endpoint
and attestor layering. R1 removes most of the same risk at a fraction of the
cost.

**R-CAP-1 (P3, port): `cap_rights_limit` on the Workload API listener.**

- **Protects against:** misuse of the listener or accepted descriptors by
  agent code paths: bind, connect, fchmod or fchown through the fd. It is
  defense in depth only. Outside capability mode the process can still reopen
  by path.
- **How:** a FreeBSD-only port file. After `net.ListenUnix`, use
  `RawConn.Control` to call `cap_rights_limit(2)` through cgo, keeping only:
  - CAP_ACCEPT, CAP_EVENT, CAP_READ, CAP_WRITE, CAP_SHUTDOWN;
  - CAP_GETSOCKOPT, CAP_SETSOCKOPT, CAP_GETPEERNAME, CAP_GETSOCKNAME;
  - CAP_FCNTL with `cap_fcntls_limit(F_GETFL|F_SETFL)`.

  Accepted sockets inherit these rights from the listener (rights(4), line 10),
  so one call covers every connection. Verify that Go's netpoll uses nothing
  else (accept4 with SOCK_NONBLOCK|SOCK_CLOEXEC, kevent, getsockopt for
  LOCAL_PEERCRED).
- **Cost and risk:** small. A missed right shows up as ENOTCAPABLE on accept
  or read, which the qualification would catch.
- **Not applicable:** key files and `data_dir`. SPIRE opens them briefly by
  path (`os.ReadFile`, atomic rename) and holds no long-lived descriptor, so
  there is nothing to limit without restructuring the disk key manager.

### 3.2 5BSD Boundary rights: no send, locked close-on-exec and close-on-fork

**What they can't do: close the documented gap (F5).** The gap is that a
connector shares its socket by fork, exec or SCM_RIGHTS. The states are
per-entry, and the client creates its own descriptor by path. So:

- The agent cannot impose CAP_XFER_NONE or a locked close-on-fork on the
  client's end.
- F1's attacker controls the connector, and would not apply them anyway.

A trusted launcher could give a workload a pre-connected descriptor with the
states set:

1. after `setuid`, and before exec, in the workload's own process, so
   LOCAL_PEERCRED records the workload's pid;
2. `cap_xfer_limit(CAP_XFER_NONE)`, `cap_clofork_limit(CAP_CLOFORK_LOCKED)`
   and `cap_cloexec_limit(CAP_CLOEXEC_ONCE)`;
3. then execve.

That still needs client SDK support: go-spiffe and Envoy dial by path and have
no "fd://" address. And it doesn't help while the path stays world-connectable,
because an attacker connects for itself. The native path where this works is
the parked channel design.

**R-BR-1 (P2, port docs, plus an optional helper): client-side self-limiting
for cooperative workloads.**

- **Protects against:** a legitimate workload that forks or execs helpers,
  plugins or shells and leaks its Workload API connection, and with it the
  stream of rotated keys, to them.
- **How:** go-spiffe accepts gRPC dial options
  (`workloadapi.WithDialOptions(grpc.WithContextDialer(...))`). A
  `5bsd-spiffe` snippet in README.5BSD, or a tiny Go package the port
  installs under `share/spire/examples`, dials the unix socket. Then, in
  `RawConn.Control`, it calls the libc wrappers:

  ```
  cap_xfer_limit(fd, CAP_XFER_NONE)
  cap_clofork_limit(fd, CAP_CLOFORK_LOCKED)
  cap_cloexec_limit(fd, CAP_CLOEXEC_LOCKED)
  ```

  All three are allowed in capability mode, and are monotonic: the process
  can't undo them. They show in `procstat -C`.
- **Cost and risk:** none to the agent. It is not a boundary against A2 (F1),
  and the docs must say so.

**R-BR-2 (P3, port): lock the agent's own descriptors.**

- **Protects against:** future external plugins, or SPIRE code changes that
  pass `ExtraFiles`, inheriting the listener, the accepted connections or the
  server connection. Go already opens everything O_CLOEXEC, and the agent has
  no `os/exec` outside go-plugin (`pkg/agent` greps clean).
- **How:** the same three calls on the listener and on every accepted
  connection, in the FreeBSD `peertracker` listener wrapper. Use cgo; the port
  already builds with cgo for go-sqlite3. Use the libsys wrappers, not raw
  syscall numbers from the 5BSD high block.
- **Cost:** one syscall triple per connection, negligible. Low value. Do it
  only together with R-CAP-1, in the same file.

**Considered and rejected: per-message sender credentials.** These are
LOCAL_CREDS_PERSISTENT and SCM_CREDS2 on each accepted socket. They would
refuse a request written by a process other than the connector. But F1's
attacker writes the request from P before the exec. Making HTTP/2 read
through `ReadMsgUnix` and judge every chunk is costly and fragile, and it is
not a boundary. Not recommended.

### 3.3 The capability plane: SwitchBoard, launch grants, roles, attributes

**Daemon unit: not possible today (F3).** For the record, a unit would give:

- coalition cleanup;
- supervised restart with backoff and a circuit breaker;
- a shield applied before exec through the manifest's `protect` list
  (`libcapbundle_parse.c:2156-2220`);
- `limits { core = 0; }` by default;
- `umask 0077`;
- the "SwitchBoard crash is fatal" model.

On that last point, a SPIRE unit and an rc.d SPIRE are equal: a SwitchBoard
crash after READY reboots the host either way.

**R-SB-1 (P2, port, gated on B1): register both binaries as exec-only
applications.**

- **Protects against:**
  - A2 and A1 tampering with or instrumenting the agent or server image;
  - an in-place rewrite of the binary while it is registered;
  - `LD_PRELOAD`/`LD_LIBRARY_PATH` injection;
  - debugging by anyone but root, including the same uid;
  - core dumps.
- **How the kernel does it.** SwitchBoard registers an exec-only unit's image
  in the kernel catalogue. Registration is keyed by vnode identity and pins
  the contents (`docs/book/src/plane/attributes.md`; `management-policy.md`;
  `authority.c:556-610`). An ordinary execve(2) of that vnode installs the
  software context:
  - the process is authority-set-id (`p_cap_authsetid`), and `setsugid()` runs
    at `kern_exec.c:1096-1114`;
  - rtld ignores `LD_*`;
  - `p_candebug` asks for PRIV_DEBUG_SUGID (`kern_prot.c` around `:2741`);
  - the core is refused under the default `kern.sugid_coredump=0`
    (`kern_ucoredump.c:252-263`).

  Neither SPIRE binary may ever opt in with `PROC_GRANTCORE_CTL`: both hold
  key material, and procctl(2) itself says so.
- **Layout** (owned by the package, per `docs/book/src/develop/packaging.md`):

  ```
  /Capabilities/Apps/SPIRE.cap/Bundle.ucl
      schema = "org.5bsd.capability-bundle"; bundle_id = "org.spiffe.spire";
      version = "1.15.4"; sequence = <port revision>; units = ["spire-agent", "spire-server"];
  /Capabilities/Apps/SPIRE.cap/Units/spire-agent.unit/Unit.ucl
      program = "spire-agent"; activation { exec = true; }
  /Capabilities/Apps/SPIRE.cap/Units/spire-agent.unit/bin/spire-agent   (root:wheel 0555)
  (same for spire-server)
  ```

  - Point `/usr/local/bin/spire-*` at the bundle programs with symlinks.
    Registration follows the vnode, so the symlinks work. Don't use hard links
    (F4's inode duplication).
  - Change `procname` in rc.d to the bundle path.
  - Declare no `attributes`: SPIRE needs no plane endpoints.
- **Cost and risk:**
  1. **F4.** Until B1 lands, one packaging error is boot-fatal on plane hosts.
     Don't ship before B1.
  2. **Upgrades.** pkg replaces the file with a new inode. Until SwitchBoard's
     folder watch reloads the catalogue, an exec of the new inode runs
     unregistered: silently weaker, but not broken. Verify the reload timing
     (E2).
  3. **Plane-off hosts.** Under stock init nothing registers, and the binaries
     run as ordinary programs.
  4. **Go in secure mode.** The Go runtime and libc treat the process as
     set-id: GODEBUG/GOTRACEBACK are ignored, and libc ignores TMPDIR and
     similar variables. That is harmless for SPIRE, and it is a benefit.
  5. **Bundle directory permissions.** A comment in `execute.c:672-676` says
     bundle verification strips the directories' permission bits. Then the
     non-root server could not exec through them by path. No code doing this
     was found, so E2 must check that `daemon -u spire` can exec the program.
  6. **No defense against F1.** Exec-only images keep the uid, so the exec
     trick still works on them.
- **Base or port:** port, gated on B1.

**Launch grants and roles.** Not applicable. `roles` is honoured only for
root-owned System bundles (switchboard(5), LAUNCH ROLES). The one role is
`responsibility`, which SPIRE doesn't need. Launch grants are for unit
launches (F3).

**Coalitions and supervised restart for rc.d.** Unavailable to rc.d daemons.
Interim, R-RC-1 (P2, port): `daemon -r` (restart on exit), or `-R 5` with a
backoff, in both rc.d scripts. Proper supervision needs B3.

### 3.4 capprotect shields and trace/core controls

**R2 (P1, port): disable debugging and cores from the first instruction of
`main`.**

- **Protects against:**
  - A2/A5: same-uid ptrace and ktrace;
  - `procstat -e/-f` and the other p_candebug views;
  - new DTrace pid-provider probes and hwpmc on the agent and server;
  - every core dump, whatever `kern.sugid_coredump` or RLIMIT_CORE say.

  P2_NOTRACE refuses the core unconditionally (`kern_ucoredump.c:255`).
- **Root is not stopped.** It can override with PRIV_DEBUG_DENIED
  (`kern_prot.c:2623-2626`, `:2757-2761`). Stopping root needs a shield, R7.
- **How:**
  - Add port files `files/src/cmd/spire-agent/harden_freebsd.go` and
    `.../spire-server/harden_freebsd.go`.
  - In `func init()`, call `procctl(P_PID, getpid(), PROC_TRACE_CTL,
    &PROC_TRACE_CTL_DISABLE)` through cgo or `unix.Syscall6(SYS_PROCCTL, ...)`.
  - Also call `PROC_NO_NEW_PRIVS_CTL` ENABLE. It goes here, after exec,
    because a no_new_privs set before the exec would make R-SB-1's secure exec
    refuse the authority.
  - Fail hard if procctl fails.
  - Add an escape hatch, `SPIRE_5BSD_ALLOW_TRACE=1`, read before the call. It
    is ignored in secure mode, which is acceptable; document it.
  - Child plugins: DISABLE is inherited at fork and reset at exec. That is
    fine.
  - In rc.d, set `: ${spire_agent_limits:="-c 0"}` and the same for
    `spire_server`. rc.subr applies limits(1).

  `proccontrol -m trace -s disable cmd` is NOT usable as a wrapper.
  proccontrol sets PROC_TRACE_CTL_DISABLE on itself and then execs
  (`proccontrol.c:361-364`, `:424`), and exec re-enables tracing
  (`kern_exec.c:1073-1074`).
- **Cost:** operators lose `procstat -f/-e`, `truss` and `gcore` on these
  processes unless they set the escape hatch. The kernel DTrace providers
  still work.

**R7 (P2 base / P3 port interim): a launcher-applied capprotect shield.**

- **Protects against** more than R2:
  - **root** ptrace, ktrace, sched and wait (CP_SF_PTRACE, KTRACE, SCHED,
    WAIT, CORE). Only the protector, or a holder of a minted token, gets
    through (mac_capability_capprotect(4)). In the 5BSD model a bare uid 0
    login is not all-powerful, so this is real.
  - post-exploit spawning, if no external plugins are configured:
    restriction flags `nofork` and `noexec`.

  Recommended flags:
  - agent: `ptrace, ktrace, core, sched, wait`, plus `nofork, noexec` when no
    external plugins are configured;
  - server: the same.

  Don't use `signal` or `sigkill`: rc.d `stop` signals from a non-protector
  shell, unless the protector relays signals. Don't use `nosock`: both dial.
  `nofdrecv` is harmless: a Go read(2) disposes of any rights a client sends.
- **How (base, B2).** Give daemon(8) an option, for example
  `--protect=ptrace,ktrace,core,...`:
  1. pdfork the child;
  2. the child waits on a pipe;
  3. daemon calls `CP_OP_PROTECT` with the process descriptor (the
     capprotect(4) example);
  4. the child does setusercontext and execs.

  The shield survives exec (capprotect(4)). daemon is the protector and keeps
  signalling the child, which also keeps `-r` restarts working. Every rc.d
  service benefits, not just SPIRE.
- **Port interim.** The root agent can self-shield (`CP_OP_SHIELD`) in the
  same `init()`, using cgo, `libcapability`'s `mac_capability_connect`
  ("capprotect") and `MAC_CAPABILITY_CALL`. The non-root server can't:
  `/dev/mac_capability` is 0600 root (mac_capability(4)). After R1 neither is
  root, so the interim helps only during the transition. Check that a root
  rc.d process may open the device on a plane-on boot (E6): the recorded
  reroot-tier issue shows raw opens refused when the device claim enforces.
- **Interplay.** A shield is refused while the target is traced (EBUSY), and
  so is R-SB-1's secure exec. Neither matters for a daemon.

### 3.5 Jails and confine

**R5 (P2, port): jail-aware callers using `ki_jid`, which kinfo_proc already
carries.**

- **Protects against:** A3. A jail's root can become any uid and so claims
  any uid-only host entry, if the socket reaches the jail. That is the
  documented "jailed callers matched by uid alone".
- **How.** In the FreeBSD attestor and the caller check, read `ki_jid` for
  the PID at accept. A process can never leave its jail, so the direction is
  monotonic: a jailed caller can't appear unjailed later. IsAlive then
  requires an unchanged jid.
  - New attestor option `jailed_callers`:
    - `"refuse"` (default): PermissionDenied for any caller whose jid is not
      the agent's own;
    - `"qualify"`: emit only `unix:jail:<name>` plus `unix:jail_uid:<name>:<uid>`
      (and `jail_gid`), and never plain `unix:uid`.
  - Get the name with jail_get(2) on the jid; `kern.proc` gives the jid, not
    the name.
  - This is the selector half of the parked design's H3. It needs no kernel
    change.
- **Cost and risk:** a port-local selector family, documented as 5BSD-only.
  The "refuse" default is a behaviour change from the parity port, but it is
  fail-closed and it closes a documented hole.

**Deployment patterns (R-JAIL-1, P2, docs):**

- **Agent per jail (preferred for tenants).**
  - Install the package in the jail (`pkg -j`), with its own join token and
    socket.
  - A jailed agent sees only its jail's processes (`p_cansee` and
    `prison_check`), so plain uid selectors mean "in this jail".
  - It needs no root (3.9).
- **Host agent, socket exposed by nullfs.** Mount the `public/` directory
  read-only into the jail, for example
  `mount -t nullfs -o ro /var/run/spire/agent/public <jailroot>/var/run/spire/agent`.
  connect(2) to a socket on a read-only nullfs should work: nullfs and UFS
  refuse write access only for regular files, directories and links. Confirm
  this in E5. Use it only with R5. Prefer it to exposing the whole
  `/var/run/spire`.
- **Jailed server: yes.** The server is a network service whose whole value is
  its keys.
  - Run it in its own jail, with a vnet or a dedicated IP, and with
    `/var/db/spire/server` inside the jail.
  - Reach the admin socket with `jexec`, or by a nullfs-exposed `private/`
    directory for the host CLI.
  - Compromise of the server process is then contained to the jail. It
    doesn't protect the keys from host root.
- **confine(1) / BSDConfine.** Not a fit for long-running identity daemons.
  It is for untrusted installers and learning-mode sessions, so no
  recommendation.

### 3.6 MAC: mac_abac, OES, Veriexec

**mac_abac (R-MAC-1, P3, docs only until B7).** mac_abac(4) and
mac_abac_ctl(8) can express "only the agent's domain reads its key files, and
nobody debugs it":

```
# label the binary and the key directory (ZFS, or UFS with multilabel)
setextattr system mac_abac "type=spire_agent_exec" /Capabilities/Apps/SPIRE.cap/Units/spire-agent.unit/bin/spire-agent
setextattr system mac_abac "type=spire_agent_key"  /var/db/spire/agent /var/db/spire/agent/*
mac_abac_ctl rule add transition exec '*' -> type=spire_agent_exec => domain=spire_agent
mac_abac_ctl rule add allow read,write,open,stat domain=spire_agent -> type=spire_agent_key
mac_abac_ctl rule add deny  read,write,open,stat '*' -> type=spire_agent_key
mac_abac_ctl rule add deny  debug '*' -> domain=spire_agent
mac_abac_ctl lock
```

- This would stop root reading the keys while the policy is locked.
- Don't recommend enforcing yet: the audit defects D1-D12 are open
  (`2026-11-15-mac-abac-audit-defects.md`). They include proc-lock deadlocks
  in context matching, a label cache race and setfmac breakage.
- Files written by atomic rename, which SPIRE uses, must get the label by
  directory inheritance or transition. Verify that before relying on it.
- Ship only as a documented example after B7.

**OES (R-OES-1, P3, docs).** oeslogger(8) can watch both daemons and their
data:

```
oeslogger -o /var/log/spire-oes.json exec ptrace
```

- It records who execs the SPIRE binaries and who attempts ptrace on them.
- It is observation, not a boundary. The recorded OES gaps apply:
  `NOTIFY_CLOSE` carries no path, and `AUTH_EXEC` sleeps under the vnode lock.
- Don't use AUTH_FILE_READ on the key paths: a dead AUTH client fails open,
  and the deadline adds latency to every key read.

**Veriexec and capimage (R-VX-1, P3, base-gated, B6).**

- The port could generate a manifest fragment at build time: sha256 of both
  bundle programs, plus `no_ptrace` and the `Unit.ucl`/`Bundle.ucl` hashes.
- Veriexec does not enforce on any shipped 5BSD image
  (`docs/book/src/capability/veriexec.md`, "honest status"). Third-party
  manifest enrollment and signing for `/usr/local` and `/Capabilities/Apps`
  is not settled.
- `O_VERIFY` on the exec-only registration (`authority.c:582`) makes R-SB-1
  veriexec-ready at no extra cost.
- mac_grantbylabel `GBL_VACCESS` could let a non-root agent hash unreadable
  binaries. It grants PRIV_VFS_READ **and** PRIV_VFS_WRITE, ADMIN and CHOWN
  (`mac_grantbylabel.c:286-296`), which is far too broad. Not recommended.

### 3.7 Crypto descriptors (kernel-held keys)

`sys/sys/cryptodesc.h` offers:

- a DTYPE_CRYPTO descriptor around one OpenCrypto session, with rights
  SIGN/EXCHANGE/...;
- kernel-generated keys (`cryptodesc_generate`), with a TTL;
- asymmetric types `CRYPTODESC_KEY_X25519` and `CRYPTODESC_KEY_ED25519` only;
- named symmetric key templates that are volatile ("module unload destroys
  every object").

SPIRE 1.15.4 key managers produce `ec-p256`, `ec-p384`, `rsa-2048` and
`rsa-4096` for the X.509 CA, the JWT signer and agent/workload SVIDs.

| Use | Feasible? |
|---|---|
| Workload SVID private keys | **No.** The X.509 Workload API and SDS hand the private key to the workload by design. |
| Server CA / JWT signer in the kernel | Only with base work: ECDSA P-256 sign in crypto descriptors (B5). OpenCrypto has no ECDSA today. Then a port KeyManager plugin that signs through the descriptor. Ed25519 X.509 CAs are not accepted by SPIRE's config, and client TLS support for Ed25519 certificates is uneven. |
| Persistence | Not needed. A kernel-generated, non-exportable key matches SPIRE's existing `KeyManager "memory"` semantics: a restart generates a new CA, and the datastore keeps the old bundle entries. |
| Agent node SVID key | Same as the CA: it needs P-256. It also breaks re-attestation after a restart with one-time join tokens. |

**R-KEY-1 (P2, port config docs).** Document `KeyManager "memory"` for the
server as the no-keys-at-rest option. It is upstream and supported, it is the
semantic twin of a future kernel-held key, and it makes the trade explicit: a
CA rotation on each restart.

- Keep `disk` for the agent, which must survive restarts with join_token
  attestation.
- Kernel-held keys stay a base item (B5), with interoperability work first, as
  the earlier notes said.

### 3.8 Channels with audit-token stamps

These are the future native path only, as parked. The cheap, incremental steps
that need no design resumption:

- R4 (below) uses the audit-token fields `kinfo_proc` already exports.
- R-BR-1's client-side locking is the same descriptor discipline that per-program
  channel lines get from the kernel (`channel-ipc-promotion.md` 5.6.1).
- **B4.** The parked design's SK3, `LOCAL_PEERTOKEN`, stands alone. It
  records the connector's audit token at connect, next to `unp_peercred`
  (`spire-workload-identity.md` 5.4). It costs 64 bytes per unpcb and one
  token fill per connect. With it the port's caller check can require:
  - equal `uniqueid`, which makes PID reuse exact;
  - equal `execgen`, which refuses the F1 exec trick for every connector
    whatever the timing.

  It does not need SK1, SK2, SK4 or SK5. Credential selectors over a shared
  socket stay as they are, which is no escalation: the sharer has the same
  credential.

**R4 (P2, port): use the audit-token fields of `kinfo_proc` in the caller
check.**

- **Protects against:**
  - PID reuse (exact instead of a microsecond start time);
  - F1 when the exec happens after the agent's accept.
- **How.** In `tracker_bsd_check_freebsd.go`:
  - snapshot `ki_uniqueid` and `ki_execgen` at `newCallerCheck`;
  - in `matchCaller`, refuse if either changed;
  - in `freebsdProcessInfo`, refuse when `discover_workload_path` is set and
    `ki_execgen` differs from the snapshot.

  The fields are 5BSD additions after `ki_sparelongs`
  (`sys/sys/user.h:223-227`: `ki_r_uniqueid`, `ki_r_execgen`, `ki_uniqueid`,
  `ki_execgen`, `ki_imageid`). Size and offsets of the FreeBSD fields are
  unchanged. gopsutil's `KinfoProc` doesn't name them, so decode them with a
  port-local struct that mirrors 5BSD's layout. Keep the existing size check
  as the build-time guard.
- **Residual.** An exec between connect and accept is not seen. The attacker
  can try to win that window (connect, then exec at once), so this narrows F1
  and does not close it. B4 closes it.
- **Cost:** small. It couples the port to the 5BSD `kinfo_proc` layout, which
  is acceptable for a 5BSD-only port.

### 3.9 The privilege split

**R1 (P1, port): run the agent as its own unprivileged user.**

- **Protects against:** F2, so that A4 against the agent yields an
  unprivileged uid instead of root.
- **What the agent needs, at acd963c3153:**

  | Operation | Check | Root needed? |
  |---|---|---|
  | LOCAL_PEERCRED on accepted socket | none | no |
  | `kern.proc.pid.<pid>` | `pget(PGET_CANSEE)` (`kern_proc.c:1660`); `see_other_uids=1` and `see_other_gids=1` are the defaults (`kern_prot.c:2064`, `:2094`) | no |
  | `KERN_PROC_PATHNAME` | `pget(PGET_CANSEE)` (`kern_proc.c:2206`) | no |
  | kqueue EVFILT_PROC NOTE_EXIT | `p_cansee` (`kern_event.c`, `filt_procattach`) | no |
  | Jailed workloads from the host | prison0 sees child prisons | no |
  | sha256 of the binary | DAC read of the file | only for binaries that aren't world-readable (fails closed) |
  | bind in `public/`; `data_dir` | owner of the directories | no |

- **How:**
  - Add a second port user, for example `spireagent`, with a uid/gid from the
    5BSD-ports UIDs/GIDs files. Change `USERS` and `GROUPS` and the
    pkg-plist/pkg-message.
  - Default `spire_agent_user="spireagent"` and
    `spire_agent_group="spireagent"`.
  - Keep `root` documented as an opt-in, only for hosts that need hashing of
    unreadable binaries.
  - **Never** run the agent as `spire`. Same uid as the server means the
    agent's compromise reads `/var/db/spire/server/keys.json`. Today's
    README sentence "Running the agent as non-root ..." doesn't warn about
    this; it should.
- **Cost and risk:**
  - Hosts with `security.bsd.see_other_uids=0` lose attestation of other uids
    (fail closed). There is no narrow grant: mac_seeotheruids is not in the
    5BSD tree (`sys/security/`), and mac_grantbylabel is too broad (3.6).
  - The docker and k8s attestors, unqualified anyway, may need more.
  - Restricting `public/` to a group of workload users (mode 0750) further
    cuts the attack surface. That is an optional rc var.

---

## 4. Ordered port-only plan (can be done now)

Each step is small, reviewable on its own, and needs no base change. Steps
1-6 can share one guest qualification run (E1, E3, E4, E5).

1. **R3 docs.** Fix F1 in README.5BSD and pkg-message: binary-only entries
   are claimable by anyone who can execute the binary, and uid+binary entries
   by any process of that uid. Recommend combining binary selectors with a
   uid owned only by the service. Add the "never run the agent as `spire`"
   warning.
2. **R1.** A dedicated `spireagent` user and group, and the rc.d default
   changed to it. Run E3 (the non-root attestation matrix).
3. **R2.** An in-process `PROC_TRACE_CTL_DISABLE` and `PROC_NO_NEW_PRIVS_CTL`
   at `init()` in both binaries, with the escape hatch, and rc.d
   `*_limits="-c 0"`. Run E4.
4. **R-RC-1.** `daemon -r` (or `-R`) in both rc.d scripts.
5. **R4.** The caller check on `ki_uniqueid` and `ki_execgen`, plus the
   path/sha256 execgen guard. Run E1 before and after.
6. **R5.** Jail-aware callers (`jailed_callers = "refuse"` by default,
   `"qualify"` opt-in), plus the R-JAIL-1 deployment docs: agent per jail,
   ro nullfs exposure, jailed server. Run E5.
7. **R-KEY-1 and R-BR-1 docs.** `KeyManager "memory"` for the server as the
   no-keys-at-rest option, and the client-side Boundary-rights dialer snippet,
   with its stated limit.
8. **R-CAP-1 and R-BR-2 (optional).** Listener rights limits, plus locked
   states on the listener and accepted connections, in one FreeBSD file.
9. **R-SB-1, only after B1 lands.** The exec-only `SPIRE.cap` bundle, rc.d
   `procname` moved to the bundle, and symlinks in `/usr/local/bin`. Run E2.

Each step keeps the build-bsd and ports README duties in AGENTS.md: the
ports README entry for security/spire is updated with each step's
user-visible change.

## 5. Items that need base work

| ID | Work | Unblocks | Priority |
|---|---|---|---|
| B1 | An invalid exec-only Apps entry must be skipped and logged, not fail the catalogue and abort SwitchBoard at boot (`authority.c:556-610`, `:712-735`; `switchboard.c:713-716`). Record it as an issue first. | R-SB-1 for any port | P1 |
| B2 | daemon(8) `--protect=<flags>`: pdfork, `CP_OP_PROTECT` before exec, daemon as protector relaying signals | R7 for every rc.d daemon, root-proof ptrace and core protection for SPIRE | P2 |
| B3 | A supervised path for third-party daemons that cannot be born in capability mode: a verified-bundle ambient class, or RC adoption of `/usr/local/etc/rc.d` services with `protect`, `limits` and coalitions. Design first, against the "declaration is the grant" rule. | Coalitions, supervised restart and manifest shields for SPIRE | P3 |
| B4 | `LOCAL_PEERTOKEN` alone (parked design SK3) | Closes F1 and exact PID reuse in the port's caller check | P2 (owner's call: it is a slice of a parked design) |
| B5 | ECDSA P-256 (and maybe P-384) sign in crypto descriptors, then a port KeyManager plugin | Non-exportable server CA and JWT keys | P3 |
| B6 | Veriexec enforcement, plus third-party manifest enrollment for `/usr/local` and `/Capabilities/Apps` | R-VX-1 | P3 (system-security track) |
| B7 | mac_abac D1-D12 fixes | R-MAC-1 as an enforcing example | P3 |

## 6. Proposed guest experiments (not run)

All are GENERIC-TEST plane-on unless noted, through the fair-slot queue, with
the SP-G2 stage plus the probes named. Each must state which kernel it booted
and report VM_CLEAN.

- **E1. The exec trick (F1).**
  - **Setup:** register `unix:sha256:<B>` alone, and `unix:uid:1001` +
    `unix:sha256:<B>`.
  - **Probe:** uid 1002 runs a probe that connects, forks, writes FetchX509SVID
    and execs B. The child reads.
  - **Expect on 53c964413a9:** the SVID for the sha256-only entry; refusal
    for the uid+sha256 entry (uid mismatch); and as uid 1001, the SVID for
    both.
  - **With R4:** refused when the exec follows accept. Report the success rate
    of the connect-then-exec race.
- **E2. Exec-only registration (R-SB-1)**, after B1:
  - `daemon -u spire` execs the bundle program by path, through the symlink;
  - `ps -o flags` shows P_SUGID;
  - `LD_PRELOAD` is ignored;
  - same-uid `truss -p` gets EPERM;
  - root ptrace still works without a shield;
  - SIGSEGV writes no core;
  - catalogue reload timing across `pkg upgrade` (new inode);
  - with B1 reverted, a deliberately group-writable bundle program shows the
    boot failure F4 predicts.
- **E3. Non-root agent (R1).**
  - Attestation of uid 1001/1002 workloads from `spireagent`.
  - sha256 of a 0555 binary passes; a 0500 binary owned by another user fails
    closed.
  - A jailed workload is seen from the host.
  - With `see_other_uids=0`, attestation fails closed.
- **E4. P2_NOTRACE (R2).**
  - As the same uid: `procstat -e`, `procstat -f`, `truss -p`, `gcore` fail.
  - As root: they succeed (PRIV_DEBUG_DENIED).
  - `kill -SEGV` leaves no core, even with `kern.sugid_coredump=1` and
    `ulimit -c unlimited`.
  - The escape hatch works.
- **E5. Jails (R5, R-JAIL-1).**
  - `public/` exposed by ro nullfs: a jailed client connects.
  - The `"refuse"` default denies it.
  - `"qualify"` emits only jail-qualified selectors, and a host uid-only entry
    does not match.
  - A jailed agent attests its own jail's processes as non-root.
- **E6. Root self-shield (R7 interim).** On a plane-on boot, an rc.d-started
  root process opens `/dev/mac_capability`, connects to "capprotect" and
  shields itself. Root `truss -p` then gets EACCES.

## 7. What this review did not do

- Read SPIRE upstream beyond the files cited.
- Measure anything.
- Check the arm64 port.

The recommendations assume amd64 at acd963c3153. The running host kernel is
older and lacks several of the cited facilities until an upgrade is installed.
