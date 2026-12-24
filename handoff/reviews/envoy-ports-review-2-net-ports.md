# Envoy net/ ports: independent code review 2

Date: 2026-12-23
Reviewer: independent code review. Read only. Nothing was built, run, fetched or
started in a guest.

Verdict: **CODE-READY, with one condition.** Before the packages are built, fix
N-M1: correct the agent-router README, or route the managed service's output to
the log. No High finding. The Lows can go to a follow-up, except the
commit-message and README wording, which can be fixed in the same change as N-M1.

## 1. Scope

Branch `net/envoy-gateway` in `/usr/obj/5BSD-ports-envoygw`, commits after
`0c52a2ef390`:

- `00d079900e5` envoy-gateway, agent-router: fetch only the Go module (L5, L12).
- `a797e80b47f` net/envoy-ratelimit: listeners logged after bind, `DEBUG_ENABLED`.
- `faeb225cbe6` net/envoy-gateway fix round 1.
- `9c7db583c0e` net/agent-router fix round 1.

What I read:

- The patched trees under `r2/wrk/.../net/<port>/work/...`, compared with the
  pristine trees under `r2/wrk-verify`. Every patched non-test file in full:
  `ratelimit_infra.go`, `hostmode.go`, `config.go`, `runner_exit.go`,
  `main.go`, infrastructure `runner.go`, host `infra.go`, `proxy_infra.go`,
  `file.go`, xDS and rate-limit xDS `runner.go`, `metrics/register.go`,
  `wasm/httpserver.go`, gatewayapi `runner.go`, aigw `run.go` and `main.go`,
  extproc `mainlib/main.go`, envoy-ratelimit `server_impl.go` and `settings.go`.
- The agent-router vendor copies, compared file by file with the gateway copies.
  These are byte-identical: `runner_exit.go`, `hostmode.go`, `infra.go`,
  `ratelimit_infra.go`, infrastructure `runner.go`, `file.go`, `certgen.go`.
  The others differ only where 1.10.0 and 1.10.1 differ upstream, or in the
  Envoy path, which aigw sets itself.
- New tests: `ratelimit_child_freebsd_test.go`, `ratelimit_lifecycle_test.go`
  (helpers), `cert_modes_test.go`, `certgen_local_host_test.go`,
  `runner_exit_test.go`, `ratelimit_failure_test.go`, the host-mode xDS,
  rate-limit xDS and config tests, aigw `run_test.go`, and the ratelimit settings
  test.
- Red overlays `r2/red/*.go`, each diffed against the file it replaces.
  `r2/scripts/compile.sh`, `r2/logs/compile-1223c.log`, `r2/SHA256.binaries`.
- The rc scripts, wrapper, environment sample, pkg-message, pkg-plists,
  Makefiles, distinfo and READMEs.
- Go 1.27 `syscall/exec_freebsd.go` and `os/exec/exec.go`, from the port's
  lang/go127 work tree.
- `/usr/src/usr.sbin/daemon/daemon.c`, `/etc/rc.subr` and
  `/etc/defaults/rc.conf`, for the rc behaviour.

## 2. Findings

### High

None.

### Medium

**N-M1. agent-router: by default the managed rate-limit service's own messages
are thrown away, but the README says the cause is in the log.**
`AR/cmd/aigw/run.go:235-236` sets the Envoy Gateway server's output to
`io.Discard` unless `--debug` is given (upstream, because of
envoyproxy/gateway#6596). That writer becomes `cfg.Stderr`
(`vendor/.../internal/cmd/server.go:88,134`, `config.go:131-132`), then the host
`Infra.Stderr` (`infra.go:116-117`), then `cmd.Stderr` of the rate-limit child
(`ratelimit_infra.go:110`).

- What happens: the service cannot bind 18081, or it rejects its Redis settings.
  `aigw run` then exits 1 and prints only `exiting on infrastructure runner
  error: host rate-limit service: exit status 1`. The envoy-ratelimit message
  that names the address or the setting is lost.
- `net/agent-router/README.5BSD:63-66` says the service "exit[s] with an error
  that names the address". `:94-97` says "the cause is in the log, under the tag
  agent-router". In the packaged rc service, which runs without `--debug`,
  neither statement is true.
- In net/envoy-gateway the same text is true: there the server's stderr is the
  process stderr, which `daemon -T` sends to syslog.
- Fix, either one:
  - Code: give the managed child the process stderr (or the aigw run log) in
    host mode, whatever `--debug` says. For example, add a writer field in
    `Infra` that aigw sets, and leave Envoy's output as upstream has it.
  - Text: say in README.5BSD (and the rc.d comment) that the cause is shown
    only with `agent_router_flags="--debug"`.

  Either change is small. The code change touches only output plumbing, so the
  evidence for exit-on-failure would still hold.

### Low

**N-L1. Commit message says the parent-death signal is SIGTERM; the code uses
SIGKILL.**
The `faeb225cbe6` message says "the child arms PROC_PDEATHSIG_CTL (SIGTERM)".
The code is `ratelimit_infra.go:116` `Pdeathsig: syscall.SIGKILL`, and the
comment there explains the choice. The README ("the kernel kills") and the test
(`TestHostRateLimitChildParentDeathSignal` wants SIGKILL) agree with the code.
SIGKILL is the right choice: nothing is left to enforce a grace.
Fix: reword the message. The branch is unpushed.

**N-L2. In envoy-gateway host mode, a managed Envoy that exits now also ends the
controller, and the README does not say so.**
`main.go:19` makes every infrastructure-runner error fatal. Upstream
`proxy_infra.go:136` stores an error when func-e cannot start Envoy or Envoy
exits by itself. func-e returns nil when it was cancelled
(`func-e/internal/envoy/run.go:78,97`), so deleting a Gateway is not affected.
The behaviour is consistent with aigw, and the `runner_exit.go` comment says it.
`net/envoy-gateway/README.5BSD:101-104` mentions only the rate-limit service.
Fix: one sentence in README.5BSD.

**N-L3. Ctrl-C in an interactive run can be reported as a failure.**
The managed child shares the controller's process group (no `Setpgid`). A
terminal SIGINT reaches both processes. If envoy-ratelimit exits before
`ctrl.SetupSignalHandler` cancels the parent context, `ratelimit_infra.go:138-142`
stores "exited without being stopped", and the process exits 1.
`WithFatalRunnerErrors` ignores only errors that arrive after the parent context
is done. The rc service is not affected, because daemon(8) signals only its
child.
Fix: start the child with `Setpgid: true`, which still works with `Pdeathsig`.
The controller then stops it in order. The child has no stdin, so job control
does not get in the way.

**N-L4. The stop decision is read twice.**
`ratelimit_infra.go:137-138` calls `processCtx.Err()` twice. A stop that lands
between the two reads keeps an unrequested exit's error but stores no runner
error. This is harmless, because the stop is already under way.
Fix: read it once into `stopping`.

**N-L5. Pass-through can still change what the controller says it manages.**
`rateLimitEnvironment` refuses only names the controller sets.
`ENVOY_RATELIMIT_BACKEND_TYPE=memcache` changes the backend away from the Redis
the controller validated. `ENVOY_RATELIMIT_REDIS_TYPE` changes how `REDIS_URL`
is read. `ENVOY_RATELIMIT_USE_PROMETHEUS=true` opens `PROMETHEUS_ADDR`, which
defaults to `:9090` on every address.
Fix: add `BACKEND_TYPE` (and `REDIS_TYPE`, if only single Redis is supported) to
the decided set. Say in the README that a pass-through can open a Prometheus
listener on every address.

**N-L6. The ENVOY_GATEWAY_HOST_* duplicate check covers only the rate-limit
ports.**
`hostmode.go:127-153` compares the xDS, HTTP, gRPC and debug ports of the
rate-limit service with each other. It does not compare them with the fixed
ports 18000, 18002, 19000, 19001 and 19003. `RATELIMIT_HTTP_PORT=18000` passes
validation and then fails at bind. `net/envoy-gateway/README.5BSD:63` ("one port
used twice stops the controller at start") claims more than that.
Fix: add the fixed ports to `used`, or narrow the sentence.

**N-L7. Kubernetes mode also validates the host variables.**
`config.go:122` runs `HostSettingsFromEnvironment` in every mode. A Kubernetes
pod that sets an invalid `ENVOY_GATEWAY_HOST_*` now fails to start, which
upstream would not do. README line 49 says the variables are read "only in
standalone mode". The practical risk is nil.
Fix: either read the variables only when the provider is host, or say "read
always, used only in standalone mode".

**N-L8. The stop grace can be raised past the rc.d check.**
`envoy_gateway_env` reaches the command through rc.subr's `env $_env` prefix
(`rc.subr:1553`), which is applied after `start_precmd`'s export. So
`envoy_gateway_env="ENVOY_GATEWAY_HOST_RATELIMIT_STOP_GRACE=600s"` replaces the
checked value. agent-router has the same gap through its environment file. Its
README states the gap (`README.5BSD:139-141`); envoy-gateway's does not.
Fix: in the precmd, refuse that name in `${name}_env` (and in the agent wrapper,
refuse a changed value after sourcing), or document it in envoy-gateway's README.

**N-L9. The default grace equals the whole shutdown budget.**
The default is `rcshutdown_timeout`, which is 90 s. The controller first stops
Envoy and only then starts the grace, and other services also stop within the
same 90 s. So a child that ignores SIGTERM is killed only after the rc.shutdown
watchdog has already fired. This is review 1's stalled-shutdown case with the
default settings. The README tells operators to set a smaller value. See owner
question Q1.

**N-L10. Comments about HOME are wrong.**
`envoy_gateway.in:83` says "daemon(8) keeps the caller's HOME". In fact
`daemon -u` sets `HOME` to the account's `pw_dir` (`daemon.c:711`; daemon.8
says so), and that is `/var/db/envoy-gateway` (UIDs:755). The `export HOME` is
therefore redundant. `README.5BSD:140` ("The rc.d script sets HOME") is true
only for the default account: with `envoy_gateway_user` set to another account,
HOME is that account's home.
Fix: drop the export, or keep it and correct the comment and README.

**N-L11. Re-moding an existing path follows symlinks.**
`file.go:38-43` and `:53-58` use `os.Stat` and `os.Chmod`. If root runs
`certgen --local` into a tree that the service account can write, a planted
symlink makes root chmod the symlink's target to 0700. The rename in
`WritePrivate` then places files in the target directory. The service account
itself can only re-mode its own files, so this is not a privilege problem when
the documented `su -m envoy_gateway` command is used.
Fix: `os.Lstat`, and refuse a symlink, or open with `O_DIRECTORY|O_NOFOLLOW` and
`fchmod`. At least state in the README that certgen must run as the service
account.

**N-L12. Test and red gaps.**
- `TestLocalCertgenPrivateModes` says "whatever umask the caller runs with" but
  does not set one. Under umask 077, the m4 red (0755/0644) produces 0700/0600
  and the test passes. The "existing wider" cases in `cert_modes_test.go` and
  `file_test.go` are red at any umask, so M4 stays pinned.
  Fix: set `syscall.Umask(0o022)` in the test and restore it.
- `red/m3-grace.go` removes `WaitDelay`; it does not restore the pre-fix 300 s
  literal. The pre-fix code passes `TestHostRateLimitChildKilledAfterStopGrace`
  whenever `-test.timeout` is over 300 s. Run the red with a timeout below 300 s
  and record that.
- The m3-grace and m3-pdeath reds end at the binary's `-test.timeout`. The
  testing alarm and the lifecycle context share that instant, so a red may fail
  by the timeout panic instead of the case's own message. Run each red case
  alone (`-test.run`).
- No vendored test pins M7, the 18001 bind failure ending `Start` in agent-router.
  The upstream `runner_test.go` is not vendored.
- `run()`'s `errors.Join(root.FatalRunnerError(serverCtx), ...)` has no test.
  The red changes only the handler.

**N-L13. Evidence records.**
`logs/compile-1223c.log` starts with "Terminated\nay": another writer
overwrote its first line ("BUILD gateway"). `scripts/compile-1223c.sh` echoes
`C1223B_OK`. Neither changes the result, `COMPILE_DONE failures=0`, but the
evidence pass should cite a clean log.

**N-L14. Managed Envoy is still orphaned by a killed controller.**
`func-e/internal/envoy/proc_attr_other.go` returns no `SysProcAttr` on FreeBSD.
The READMEs state this. The same `Pdeathsig: SIGKILL` that M3 uses would work
through a vendor patch adding `proc_attr_freebsd.go`. Optional follow-up.

### Checked and correct

- PROC_PDEATHSIG_CTL is armed in the child, between fork and exec, by Go's
  `forkAndExecInChild1` (`exec_freebsd.go:213-235`). Go then compares `getppid()`
  with the parent pid taken before the fork and signals itself if the parent is
  already gone, so a parent death between fork and arming is not missed.
  FreeBSD delivers the signal on the parent process's exit, not on a thread's
  exit (Linux has that thread pitfall), and keeps it across exec of a non-set-id
  image. The test reads it back with `PROC_PDEATHSIG_STATUS` (12, P_PID 0).
  The build tag excludes 386 and arm, where `procctl`'s 64-bit id is split.
- The environment: the managed list, then `ENVOY_RATELIMIT_*` sorted.
  - A pass-through of a decided name, including the three `DEBUG_*` names, is
    refused, and the error names only the variable.
  - Nothing else is inherited (no PATH, HOME or TZ, as documented).
  - Provider keys and the seeds do not start with the prefix, so they never
    reach the child. The test pins `OPENAI_API_KEY`.
- The stop:
  - SIGTERM through `cmd.Cancel`; `WaitDelay` is the grace; SIGKILL after it;
    always reaped.
  - With no grace set, the stop waits without a bound, as documented.
  - A clean exit after SIGTERM (`context.Canceled`) or death by SIGTERM counts
    as a stop. SIGKILL or any other status is an error.
  - The mutex is not taken by the waiter.
- Exit on failure: the infrastructure runner error cancels the server context
  with a cause. The server shuts down in order: Envoy first, then the rate-limit
  child (`proxy_infra.go:37-51`). Then `main` exits 1. An error that arrives
  after a signal-driven shutdown is not recorded.
- Kubernetes mode: the Kubernetes infra stores no runner errors, so the handler
  never fires there. All listener and file changes are behind
  `IsRunningOnHost()`.
- `WritePrivate`: CreateTemp 0600 in the same directory, Write, Sync, Close,
  Rename. The temporary file is removed on every failure, and every error is
  checked. `Write` now checks Close. The rename never reuses a wider file.
- rc scripts:
  - rc.subr never sees `agent_router_env_file`: it is unset after
    `load_rc_config`, and run_rc_command reads it only at `rc.subr:1215-1222`.
  - The grace is checked and exported in the precmd.
  - Directories get the service group, and match the plists.
  - `err` inside the precmd ends only the subshell that rc runs each script in.
- envoy-ratelimit:
  - All three "Listening" lines follow their bind.
  - A failed debug bind is fatal, as the README says.
  - `Stop()` checks the nil debug listener.
  - `DEBUG_ENABLED` defaults to upstream behaviour.
- 00d079900e5: the module zip contains `LICENSE` and
  `examples/standalone/quickstart.yaml`. distinfo keeps the same hashes under
  the new DIST_SUBDIR.

## 3. Review 1 findings

| Finding | Status | Note |
|---|---|---|
| M1 runner errors dropped | Fixed | Host mode only. Also makes an Envoy exit fatal (N-L2). Interactive Ctrl-C race (N-L3). |
| M2 child inherits environment | Fixed | Allowlist plus refusal of decided names. Gaps in N-L5. |
| M3 orphan, 300 s grace, debug port | Fixed | SIGKILL pdeathsig (message says SIGTERM, N-L1). Grace from rc.conf (N-L8, N-L9). Debug listener closed by default. |
| M4 key file modes, Flush/Close | Fixed | Both ports. Symlinks followed (N-L11). Umask-dependent certgen red (N-L12). |
| M5 wildcard listeners | Fixed | 18000, 19001, 18002 and aigw 1064 on loopback in host mode, configurable. Documented. |
| M6 no real-child test | Fixed in code, not run | Real child: environment, pdeathsig, killed controller, kill after grace, exit as runner error. Mode tests. Reds for M1-M4. Guest run pending. |
| M7 vendored 1.10.0 drift | Fixed | file.go vendored; 18001 bind in `Start`. No vendored test (N-L12). |
| M9 branch combination | Not done | Out of scope, as stated in the brief. |
| L4 rc directory group | Fixed | No validate mode exists for envoy-gateway or aigw. |
| L5 unused GitHub tarball | Fixed | 00d079900e5. |
| L7 ratelimit Listening lines | Fixed | a797e80b47f. |
| L8 aigw literals | Fixed | Flags with documented defaults. |
| L9 secrets read once | Fixed | README. |
| L10 test headers | Fixed | New test files carry the header. |
| L11 top-level README | Fixed | Rewritten. |
| L12 pkg-message, PLIST_FILES | Fixed | UCL. Moved. |
| L13 HOME for the wasm cache | Fixed | Comment and README wording wrong (N-L10). |

## 4. Owner questions

- Q1. Stop-grace default. Keep `rcshutdown_timeout` (90 s), which is the whole
  shutdown budget, so the kill never comes before the watchdog? Or choose a
  stated share of it? Recommendation: keep the rc.conf knob. Keep the default
  equal to `rcshutdown_timeout` only if a hung child may stall shutdown until
  the watchdog. Otherwise require an explicit value in rc.conf when rate
  limiting is configured, and refuse to start without one.

## 5. Verdict

**CODE-READY**, on one condition: N-M1 is fixed, by the README text or by the
small output change, before the packages are built. The packages carry the
README, and the rc service is the configuration the evidence will exercise.

Fold N-L1 (commit wording), N-L2 and N-L10 (text) into the same change. The
other Lows can be a follow-up. For the evidence pass:

- run each red case alone, with `-test.timeout` below 300 s for m3-grace;
- set a umask of 022 for the certgen red, or note the umask used.

## Re-check: abcb1b4f1e1 (review 2 lows)

Date: 2026-12-24. Reviewer: independent code review, diff re-check only.
Read: `git show abcb1b4f1e1` (17 files, both ports), the agent-router copies
diffed against the gateway patches (ratelimit_infra.go, file.go and the
func-e files have byte-identical bodies), the pristine func-e
`proc_attr_linux.go`/`proc_attr_other.go`/`run.go` under
`/usr/obj/5BSD-envoygw-work/r2/wrk-verify`, `envoy_gateway.in` at the tip, the
red overlays under `r2/red/`, and `r2/logs/compile-1223d.log`. Nothing was
built, run or fetched. N-M1 was settled in a7a9161cc2c (README) and is not
re-checked here.

| Finding | Status at abcb1b4f1e1 | Note |
|---|---|---|
| N-L1 commit says SIGTERM | Not changed | Pushed history is not rewritten; record only. |
| N-L2 Envoy exit is fatal, undocumented | Fixed (text) | README.5BSD 106-110. |
| N-L3 Ctrl-C race | Fixed | `SysProcAttr{Pdeathsig: SIGKILL, Setpgid: true}`. Go's FreeBSD fork code applies both; daemon(8) still signals only its child. Residual R1 below. |
| N-L4 stop read twice | Fixed | `stopping := processCtx.Err() != nil`, used for both decisions. |
| N-L5 pass-through moves backend | Fixed | `BACKEND_TYPE=redis`, `REDIS_TYPE=SINGLE`, `USE_PROMETHEUS=false` are in the managed list, so the existing decided-name refusal rejects `ENVOY_RATELIMIT_{BACKEND_TYPE,REDIS_TYPE,USE_PROMETHEUS}`. Names and defaults match envoy-ratelimit's settings (redis type compared case-insensitively there). New test `TestHostRateLimitEnvironmentBackendDecided`; the managed-environment test lists the three. |
| N-L6 port clash check | Fixed (text, narrowed) | README now says only the variables are cross-checked and lists the fixed ports (18000, 18002, 19001, 19003, admin). |
| N-L7 host vars validated in Kubernetes mode | Fixed (text) | "checked at start in either mode ... take effect only in standalone mode". |
| N-L8 `envoy_gateway_env` overrides the grace | Fixed (text) | Documented in README 123-126; the code gap stays (allowed by the review's "or document"). |
| N-L9 default grace = shutdown budget | Open | Owner question (Q1 here, Q-E8 in the status file). |
| N-L10 HOME comments | Fixed | Redundant `export HOME` removed; `daemon -u` (command_args line 47) sets HOME to the account's home; README says so for any account. |
| N-L11 symlink re-mode | Fixed for the final component | `lstatNoLink()` refuses a symlink in `MkdirPrivate` and `RestrictPrivate`; `TestPrivateModesRefuseSymlinks` checks both and that the targets' modes are unchanged. Residuals R2, R3 below. |
| N-L12 test and red gaps | Mostly fixed | Certgen test sets umask 022 and restores it. agent-router vendors upstream 1.10.1's `TestStartConfigServerListenFailed` (holds its own loopback port, so it never depends on 18001) with red `m7-rlrunner.go`. `red/m3-grace.go:130` restores the 300 s literal; m2/m3 reds regenerated on the new source (they carry `Setpgid` and the single read). Still open: a test of `run()`'s `errors.Join` (the commit says so), and running each red alone with `-test.timeout` < 300 s (evidence pass). |
| N-L13 evidence log | Fixed | `compile-1223d.log` starts cleanly ("BUILD gateway") and ends `COMPILE_DONE failures=0`; 38 TEST lines. |
| N-L14 managed Envoy orphaned | Fixed | Vendored `proc_attr_freebsd.go` returns `{Pdeathsig: SIGKILL}`, identical to upstream's Linux file; `proc_attr_other.go` becomes `!linux && !freebsd`, so exactly one definition builds. func-e runs Envoy in-process (`run.go:38`), so the controller is Envoy's parent and its death fires the signal. `SysProcAttr.Pdeathsig` exists on every FreeBSD GOARCH, so no build tag is needed. Not tested (upstream does not test it on Linux either); see R4. |

### Residuals from the re-check (all Low)

- **R1. Ctrl-C can still end an interactive run with status 1 through
  Envoy.** func-e starts Envoy without `Setpgid` (upstream, unchanged), so a
  terminal SIGINT reaches Envoy too; if Envoy exits before the controller's
  context is cancelled, N-L2's fatal-Envoy rule reports it. Upstream has the
  same race on Linux, and the rc service is not affected. Record in the
  README's interactive notes, or add `Setpgid: true` to the vendored
  FreeBSD `processGroupAttr()` (func-e stops Envoy itself on cancel).
- **R2. Only the last path component is checked.** `MkdirAll` and the
  `WritePrivate` rename still follow a symlinked parent directory. With the
  documented `su -m envoy_gateway` certgen this is not a privilege problem
  (README line 17), as review 2 said; root running certgen into a tree the
  account can write remains the case to avoid. One README sentence ("run
  certgen as the service account, never as root") would close the text side.
- **R3. Check-then-chmod window.** `os.Lstat` then `os.Chmod` (which follows
  links) leaves a swap window. `unix.Fchmodat(AT_FDCWD, path, mode,
  AT_SYMLINK_NOFOLLOW)` (FreeBSD supports lchmod semantics) would remove it
  in one call. Same trust argument as R2. Also note the behaviour change: a
  config home or certs directory that an operator made a symlink now fails
  start with "is a symbolic link"; worth one README line.
- **R4. No evidence yet for the func-e parent-death patch.** The guest
  "killed controller" case covers the rate-limit child; add the managed Envoy
  to it (kill -9 the controller, then require no envoy process) so N-L14 is
  shown, not inferred.
- **R5 (cosmetic).** agent-router README.5BSD line 58 was not refilled
  (132 columns).

### Verdict at abcb1b4f1e1

**CODE-READY.** Every review-2 Low is fixed or documented except N-L9 (owner
question) and the `run()` join test, both stated in the commit. The
vendored func-e patch is correct and minimal; the symlink refusal is
correct for the case the review named. Evidence as before (packages built
from this tip, guest lifecycle run), plus R4 and the reds run singly with
`-test.timeout` below 300 s.
