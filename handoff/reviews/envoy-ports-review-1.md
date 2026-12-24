# Envoy ports: independent code review 1

Date: 2026-12-22
Reviewer: independent code review (read-only; no build, fetch, guest or make target was run)

Verdict: **NOT READY**. Blocking: www/envoy H1, H2, H3 (the fetch and build
recipe). The three gateway-branch ports have no High finding, but M1-M6 should be
fixed before their evidence pass starts, because each changes code or packaging
that the evidence would have to cover.

## 1. Scope and what I read

Trees and commits (all verified clean, tips as stated):

- `/usr/obj/5BSD-ports-envoy`, branch `www/envoy-current`, `5d2b1e164bf` on
  `53c964413a9` (www/envoy 1.40.2).
- `/usr/obj/5BSD-ports-envoygw`, branch `net/envoy-gateway`: `56ba30955de`
  (net/envoy-ratelimit), `a0d9043986b` (net/envoy-gateway 1.10.1), `0c52a2ef390`
  (net/agent-router 1.3.0), same base.
- Snapshot `/home/koryheard/5bsd-designs/reviews/envoy-source-snapshot-20261222T211453Z`:
  manifest sha256 `b0e54547...e7a6` matches, all 104 files verify, and
  `envoy.patch` / `gateway-agent.patch` are byte-identical to
  `git format-patch --stdout 53c964413a91..HEAD` of the two branches.

Read in full: all four port Makefiles, distinfo, pkg-plist, pkg-descr,
pkg-message, rc scripts, the agent-router wrapper, the samples, every patch under
`files/` of the four ports, the four commit messages and stats, the four port
READMEs and the top-level README.5BSD hunk, `Mk/bsd.port.mk` target sequencing,
`Mk/Uses/go.mk`, and the UIDs/GIDs files on both branches.

Read in the built work trees (the code the patches produce):
`/usr/obj/5BSD-envoygw-work/wrk/.../gateway@v1.10.1`,
`.../ai-gateway@v1.3.0` (with vendored gateway v1.10.0),
the ratelimit tree, and the www/envoy built WRKSRC for the patched files.

Evidence read: `recon-20261222/results.txt` and `results2.txt`;
`regress-20261222/` (compile script and log, binary hashes, guest script,
launcher, both red overlays); `runs/envoy-regress-r1`, `r2`, `r3` serial logs and
result files; serial logs of the other Envoy-work guest runs for the watchdog
survey only; the clean-builder scripts and the three failed clean-builder runs.

Read after my own pass: the "Takeover hand-back" section of
`envoy-ports-implementer-checklist.md`, `envoy-ports-completion-audit.md`, and the
Desktop handoff. Not re-read this session: `process.md` and
`implementer-checklist.md` (rules taken from AGENTS.md).

Path shorthand below: `EG` =
`/usr/obj/5BSD-envoygw-work/wrk/usr/obj/5BSD-ports-envoygw/net/envoy-gateway/work/github.com/envoyproxy/gateway@v1.10.1`,
`AR` = `.../net/agent-router/work/github.com/envoyproxy/ai-gateway@v1.3.0`,
`EW` = `/usr/obj/5BSD-envoy-work`, `GW` = `/usr/obj/5BSD-envoygw-work`.
Port file paths are relative to their worktree.

## 2. Findings

### High (blocking)

**H1. www/envoy runs the distfile's code before its checksum is verified.**
`www/envoy/Makefile:60-93` (`post-fetch`). `Mk/bsd.port.mk:5518-5524` puts
`post-fetch` in `_FETCH_SEQ` (700), and `checksum` depends on `fetch`
(`bsd.port.mk:4017`); the distinfo check runs afterwards, as step 100 of
`_EXTRACT_SEQ`. So `post-fetch` extracts the tarball, applies the patches, and
runs `bazel fetch` on it (which executes repository rules and module extensions
from the tree, and the downloaded Linux `cargo-bazel` helper) before anything has
compared the tarball with distinfo.

- Failure: a truncated or substituted `envoyproxy-envoy-v1.40.2_GH0.tar.gz` in
  DISTDIR is extracted and its Starlark is executed with network access during
  `make fetch`. The ports contract is that nothing from a distfile is used before
  `checksum`. poudriere runs the fetch phase with network and the ports tree's
  privileges for that phase.
- Fix I would accept: do no extraction or execution in `post-fetch`. Either
  (preferred) publish the Bazel dependency closure as distfiles with distinfo
  entries (see H3) so no port-private fetch step exists, or move the Bazel fetch to
  a target that depends on `checksum` and runs on the already extracted and patched
  WRKSRC, and say in the Makefile that this port needs network after checksum
  (which poudriere will not give it; see H3).

**H2. `post-fetch` is not idempotent; a second `fetch` fails.**
`www/envoy/Makefile:61-68`: the tarball is extracted over
`${WRKDIR}/bazel-prefetch` and every `files/patch-*` is applied again, with no
cookie and no cleanup. `post-fetch` runs on every invocation of `fetch` (fetch has
no cookie), and `checksum`, `makesum`, `extract`, `build` all invoke `fetch`.

- Verified: I replayed the extract-and-patch loop twice in the session scratchpad.
  Pass 1 applied; pass 2 failed at `patch-bazel-freebsd` (already-applied hunks),
  which with `|| exit 1` stops the target.
- Failure: `make fetch && make build`, `make checksum` after a fetch, `make
  makesum`, or poudriere (separate fetch and checksum phases in one WRKDIR) all
  fail in the second `post-fetch`. If the patches happened to reverse-apply instead
  the fetch would run on an unpatched tree. A single `make package` from clean also
  pays for a second full extract unless the first pass is the only one.
- Fix: removed by the H1 fix. If a prefetch tree is kept at all, recreate it from
  scratch each time (`${RM} -r` first) or guard it with a cookie, and do not keep
  it under WRKDIR, which `fetch` is not supposed to populate.

**H3. The Bazel dependency closure is not in distinfo, and no clean build of the
committed port exists.**
`www/envoy/distinfo` records one file. Everything else the build consumes (899
registry files, all `http_archive` and Go SDK tarballs, the rules_rust crates, and
the Linux `cargo-bazel` generator, whose URL and SHA256 are only in
`www/envoy/Makefile:28-29`) is downloaded by Bazel into
`${DISTDIR}/bazel-repository-cache` (`Makefile:79`).

- Integrity: the downloads I checked are pinned. `--lockfile_mode=error` plus the
  patched `MODULE.bazel.lock` fixes the registry files and module archives by hash;
  the Go SDK tarballs carry sha256 in `patch-bazel-freebsd`; the generator has its
  SHA256 passed in. Not checked: that every repository rule reached by
  `//source/exe:envoy-static` carries an integrity value (I did not enumerate all
  `http_archive`/`http_file` calls of the patched tree), and what the
  `aspect_tools_telemetry` module extension that the lock patch adds does at fetch
  time.
- Reproducibility: the cache is not a distfile. It is not mirrored, not listed in
  distinfo, not carried into a poudriere builder unless DISTDIR is shared
  read-write, and `make makesum`/`distclean` do not know about it. A build on any
  machine that has only the distinfo-listed distfile needs network in `post-fetch`
  (and, if the cache is incomplete, fails at build because of
  `--repository_disable_download` at `Makefile:104`, which is the correct flag).
- Proof: none. The three clean-builder runs under
  `EW/clean-builder` failed (r1 startup Error 37, r2 JVM SIGILL Error 134, r3
  BoringSSL ContentLengthMismatch Error 2). The offline split scripts
  (`fetch-fresh.sh`, `prepare-input-offline.py`, `guest-build-envoy-offline.sh`,
  `run-offline.sh`) were never run. The shipped archive
  `EW/packages/All/envoy-1.40.2.pkg` (sha256 `6c10d258...4c44`) is an incremental
  host rebuild (`GW/recon-20261222/rebuild-pgv.sh`) on top of a tree first built
  from an earlier Makefile (before the `--batch` edit, per the handoff). So there
  is no from-scratch build of the committed Makefile, in any environment, and no
  evidence that the offline build closure is complete.
- Fix I would accept, in order of preference: (a) generate a pinned list of every
  repository-cache entry (URL, sha256, size) and ship it as `DISTFILES` with
  distinfo lines, fetched by the normal ports fetch, then seed Bazel's
  `--repository_cache`/`--distdir` from DISTDIR in `post-extract`; or (b) one
  5BSD-hosted tarball of the repository cache as a second distfile in distinfo.
  With either, `post-fetch` disappears and H1/H2 go with it. Then one clean,
  network-less build from the committed port (the offline clean-builder), with the
  resulting package's hash recorded.

### Medium

**M1. Runner errors are dropped by the packaged `envoy-gateway`; a failed
managed rate-limit service leaves the gateway running without it.**
`EG/cmd/envoy-gateway/main.go:18` passes `root.GetRootCommand(nil)`;
`EG/internal/cmd/server.go:63-66` calls the handler only when non-nil.
`EG/internal/infrastructure/runner/runner.go:196-198` only logs "failed to create
ratelimit infra" and does not retry until the next rate-limit infra update.
`ratelimit_infra.go` stores the child's Wait error to the runner error map, which
nobody reads in this binary.

- Scenario: the rate-limit child cannot start (certificate missing, port 18081 in
  use, Redis URL rejected) or exits later. The rc service stays "running". Routes
  with `failClosed: false` (the Envoy Gateway default) are then served without any
  limit; with fail-closed they answer errors. Only a log line says so.
- Fix: in host mode pass an error handler in the packaged binary that logs and
  exits non-zero for the infrastructure runner (aigw already does:
  `AR/cmd/aigw/run.go:236-237`), or restart the child with a bounded policy;
  either way add a real-child test (M6). Owner question Q3.

**M2. The managed rate-limit child inherits the whole parent environment.**
`EG/internal/infrastructure/host/ratelimit_infra.go:92`
(`cmd.Env = append(os.Environ(), ...)`); same code in the agent-router vendor copy.

- Scenario 1 (secrets): the agent-router wrapper exports the entire environment
  file (`net/agent-router/files/agent-router-service.in:13-15`, `set -a`), so
  provider API keys and both encryption seeds are in the `envoy-ratelimit` child's
  environment, readable by anything that can read that process's environment and
  present in a core dump of a program that has no use for them.
- Scenario 2 (configuration): envoy-ratelimit is configured entirely by
  environment variables. Any setting the patch does not override is taken from the
  operator's environment (for example `REDIS_AUTH`, `REDIS_PERSECOND*`,
  `USE_STATSD`, `STATSD_HOST`, `LOG_LEVEL`, `BACKEND_TYPE`): a variable set for an
  unrelated reason silently changes the managed service.
- Fix: build the child environment from an explicit allowlist (PATH, HOME, TZ, the
  values the patch sets, and a documented `ENVOY_RATELIMIT_*` pass-through if one
  is wanted). Pin with a test that reads the child's environment.

**M3. Managed child lifecycle gaps: orphan on parent death, 300 s grace against
a 90 s rc.shutdown watchdog, plaintext side ports.**
`ratelimit_infra.go:88-124`, `:29` (`rateLimitShutdownGrace = 300 * time.Second`),
`:93-95`; `net/envoy-gateway/files/envoy_gateway.in:36-42`,
`net/agent-router/files/agent_router.in:19-23`.

- Orphan: the child is started with no process-group, no `PROC_PDEATHSIG_CTL`, no
  procdesc. If the controller is killed (SIGKILL, OOM, panic), the child keeps
  18080-18082 bound and the next service start fails at bind, which M1 turns into
  "running without rate limiting". As read, this follows from `exec.CommandContext`
  with a `WithoutCancel` context and no `SysProcAttr`; not reproduced.
- Grace: `rc.d stop` sends SIGTERM to the controller, which waits up to 300 s for
  the child. `rc.shutdown` allows 90 s in total (the watchdog seen in r2). A child
  that does not exit on SIGTERM stalls system shutdown until the watchdog kills the
  rc.shutdown script. The value is a literal with no stated basis (design rule: no
  guessed constants); the checklist's "no guessed timeouts" is not accurate here or
  for the literal "1s" in M-agent below.
- Side ports: health 18080 and debug 18082 are plaintext HTTP on loopback; the
  debug port exposes pprof and the loaded rate-limit configuration to every local
  user. README line 40 says mTLS covers "gRPC connections", which is accurate, but
  the debug port's exposure is not stated.
- Fixed ports: 18080-18082, 18001 (and 18000, 19000, 19001, 18002) are constants,
  so two controllers on one host (envoy-gateway and agent-router, both packaged)
  collide. The READMEs say one controller per host network namespace; nothing in
  the packages enforces or detects it, and with M1 the second one degrades
  silently.
- Fix: arm `PROC_PDEATHSIG_CTL` (SIGTERM) in the child or hold it by procdesc;
  bound the grace by a value derived from the service's stop budget and document
  it in the rc script; state the debug port exposure in the README or disable the
  debug listener; make the second controller fail at start (falls out of M1).

**M4. Private-key file modes are not what the commit messages and READMEs say.**
- net/envoy-gateway: `patch-internal_utils_file_file.go` hardens only `WriteDir`
  (`EG/internal/utils/file/file.go:36-49`: 0700 directory, 0600 file, both
  re-chmodded). `Write` stays 0644 (`file.go:15-16`), and
  `EG/internal/infrastructure/host/infra.go:138-184` (`maybeGenerateCertificates`,
  run at every start when any of the three files is missing) creates the directory
  0750 and writes `tls.key` with `file.Write`. In the packaged layout the parent
  `/var/db/envoy-gateway` is 0750 (pkg-plist line 1), so the exposure is the
  service group, not the world; with a `configHome` elsewhere it is world-readable
  subject to umask.
- net/agent-router: the vendored `file.go` is not patched at all
  (`AR/vendor/github.com/envoyproxy/gateway/internal/utils/file/file.go:16` 0644,
  `:33` 0755) and `aigw run` runs `certgen --local` on every start
  (`AR/cmd/aigw/run.go:99-108`). Under the rc wrapper `umask 077`
  (`agent-router-service.in:23`) masks this. Run by hand, as README lines 28-34
  show, the keys and the OIDC HMAC secret are 0644 in 0755 directories under
  `~/.config/envoy-gateway/certs`.
- `write()` also ignores the `Flush` and `Close` results (`file.go:29`), so a
  short write of a key is reported as success (upstream code; the patch touches
  this function).
- No create/chmod race in the patched `WriteDir`: `OpenFile` creates with 0600
  before data is written, and the directory is 0700 before the file is created.
  An already existing file keeps its old mode until the trailing `Chmod`, and
  `O_TRUNC` of an existing 0644 file means the new key is briefly in a file opened
  earlier by another reader; acceptable given the 0700 directory.
- Fix: make `Write` take a mode (or add `WritePrivate`) and use 0600/0700 in
  `maybeGenerateCertificates`; add the same `file.go` patch to the agent-router
  vendor set; check Flush/Close; assert modes in `certgen_local_host_test`. Until
  then the README sentences "same private certificate files"
  (envoy-gateway README.5BSD:56-59, agent-router README.5BSD:78-81) and the
  a0d9043986b message ("0700 directories, 0600 files") overstate.

**M5. Listeners that bind the wildcard address in host mode.**
- Main xDS, 18000: `EG/internal/xds/runner/runner.go:57`
  (`XdsServerAddress = "0.0.0.0"`), `:254-255`. mTLS with client certificate
  required, so it is authenticated, but it is reachable from the network. The
  a0d9043986b message says "xDS bootstrap and the rate-limit xDS server use
  127.0.0.1", which is true for the bootstrap destination and for 18001
  (`EG/internal/globalratelimit/runner/runner.go:113`) and silent about the 18000
  listener.
- Controller metrics, 19001: `EG/api/v1alpha1/envoygateway_types.go:27`
  (`GatewayMetricsHost = "0.0.0.0"`), `EG/internal/metrics/register.go:110`.
  Plain HTTP, unauthenticated.
- Wasm cache server, 18002: `EG/internal/wasm/httpserver.go:127` (`":%d"`),
  started unconditionally from `EG/internal/gatewayapi/runner/runner.go:201`
  (TLS; Wasm is disabled in the packaged Envoy, so the listener has no client).
- The same three in the agent-router vendor copy (vendored runner.go:53 for xDS).
- README envoy-gateway:38-39 "All four bind loopback" is true for the four ports
  it names and reads as a statement about the service.
- Fix: bind 18000 and 19001 to 127.0.0.1 in host mode (the patch already does
  this for 18001 with the same `IsRunningOnHost()` test), and either do not start
  the Wasm server in host mode or bind it to loopback; or keep upstream behaviour
  and say so in both READMEs and pkg-message. Owner question Q2.

**M6. The managed rate-limit service has no test that starts a process, and the
two new tests were never run green/red.**
`net/envoy-gateway/files/patch-internal_infrastructure_host_ratelimit__lifecycle__test.go`
(six cases) drives a fake `rateLimitProcess{cancel, done, err}`. Nothing tests the
real `exec.CommandContext` path: that SIGTERM is what `cmd.Cancel` sends, that
`WaitDelay` kills and reaps, the environment contents, the loopback and mTLS
variables, a failed start, or a bind conflict.
`patch-internal_cmd_certgen__local__host__test.go` checks only
`VerifyHostname("localhost")` on the three leaf certificates; it does not assert
file modes. Neither test is in `GW/regress-20261222/compile.sh`'s eight binaries,
and neither has a red. The a0d9043986b message says "with lifecycle tests"; they
exist, but the checklist's "Undo/cleanup results checked ... pinned by
ratelimit_lifecycle_test" is a pin on fakes that has not been run in a guest.
- Fix: add a real-child case (a small test helper binary standing in for
  `envoy-ratelimit` via the `rateLimitBinaryPath` variable: start, SIGTERM
  observed, kill after an injected short grace, start failure reported, environment
  allowlist) and a mode assertion; run all of it green on fix and red on revert in
  the guest harness.

**M7. agent-router vendors gateway 1.10.0; a failed 18001 bind is only logged.**
In the vendored `internal/globalratelimit/runner/runner.go` the listen happens
inside the goroutine (1.10.0 shape), so a bind failure of the rate-limit xDS
server is logged and `aigw` continues; in 1.10.1 (`EG/.../runner.go:116`) it is
returned from `Start`. The agent-router commit message says the vendored gateway
"carries the same host-mode patches as net/envoy-gateway". Drift list (answer to
Q2 of the brief):
- identical bodies: nine vendor patches;
- line offsets only: three;
- different context: `globalratelimit/runner/runner.go` (above);
- intentionally shorter: host `proxy_infra.go` omits the `EnvoyPath` hunks (aigw
  passes `api.EnvoyPath(envoyBinaryPath)` itself; not a defect);
- missing: no vendor copy of `patch-internal_utils_file_file.go` (M4).
- Fix: add the file.go vendor patch; make the vendored 18001 listen fail `Start`
  as 1.10.1 does (or move agent-router to a gateway 1.10.1 vendor); correct the
  commit message wording at the next commit that touches it.

**M8. www/envoy dependency set is not upstream's 1.40.2 closure.**
`www/envoy/files/patch-bazel-freebsd` (774 lines) changes the registry pin, moves
`.bazelversion` 8.8.1 to 9.3.1, bumps a number of module versions, removes
emsdk/v8/wamr/wasmtime, and `patch-MODULE.bazel.lock` (4270 lines) rewrites the
lock (lockFileVersion 28; registryFileHashes 870 to 899; rules_nodejs extension
removed, `aspect_tools_telemetry` extension added).
- Consequence: the package is Envoy 1.40.2 source against dependency versions
  upstream did not test together. Which bumps Bazel 9 forces and which are
  incidental is not recorded in the port. The lock cannot drift silently
  (`--lockfile_mode=error` fails loudly), but any later change to
  `patch-bazel-freebsd` needs the lock patch regenerated by a networked Bazel run,
  and nothing in the port says how.
- Other items in the same patch: a hard-coded `/usr/local/bin/python3.12` and an
  `rctx.which("python3")` fallback (breaks when the default Python flavor changes
  or LOCALBASE differs; the Makefile already has `PYTHON_CMD`); libevent reuses
  the Apple configuration on FreeBSD (builds; correctness of the generated
  `event-config.h` values for FreeBSD not checked); hand-edited rules-rust hunk
  headers.
- Fix: add to README.5BSD a table of each dependency moved off the 1.40.2 pin with
  the reason, and the exact command that regenerates the lock patch; replace the
  hard-coded Python path with `PYTHON_CMD` through `--repo_env`; say what
  `aspect_tools_telemetry` does or disable it (not checked).

**M9. Branch combination and ordering.**
- On `net/envoy-gateway` the tree still has www/envoy 1.26.1, and
  `net/envoy-gateway/Makefile` has `RUN_DEPENDS= envoy>=1.40.2:www/envoy`:
  the three gateway commits are only installable after www/envoy merges.
- UIDs/GIDs: 414 (envoy, `/usr/obj/5BSD-ports-envoy/UIDs:363`, `GIDs:358`) and 415
  (agent_router, `/usr/obj/5BSD-ports-envoygw/UIDs:364`, `GIDs:359`) replace
  adjacent `# free` lines, so merging the two branches conflicts textually in both
  files. 805 (envoy_gateway) and `net/Makefile` do not conflict.
- All three ids were free on the base, and UID equals GID for each.
- Fix: merge `www/envoy-current` first, rebase `net/envoy-gateway` on it, resolve
  by keeping both lines in numeric order (414 envoy, then 415 agent_router). The
  rebase changes the three gateway commit hashes; refresh the snapshot manifest.

**M10. `MAINTAINER= danfe@FreeBSD.org` on a 5BSD-rewritten port.**
`www/envoy/Makefile:10`. The port is now a 5BSD Bazel 9 build with local patches
that the FreeBSD maintainer did not write and will not receive reports for.
Fix: `kory@5bsd.org`, as on the other three ports. Owner question Q1.

### Low

- L1. `www/envoy/files/`: the five LEGACY_REGISTER_FACTORY listener-filter
  patches are no-ops against 1.40.2 (the patched lines are token-equivalent to
  upstream); drop them. `patch-source_common_network_io__socket__handle__impl.h`
  and the original_dst `config.cc` patch apply only with fuzz (confirmed in
  `results2.txt`); regenerate with `make makepatch`. Several patch headers are
  stale.
- L2. The 5d2b1e164bf message lists the new FreeBSD patches and says obsolete 1.26
  patches were dropped, but does not mention the retained inherited ones
  (io_socket_handle `in_pktinfo` to `in_addr`, the listener-filter patches).
- L3. `www/envoy/files/envoy.yaml.sample`: the listener binds `0.0.0.0:10000`. A
  sample that an operator copies should bind loopback. `envoy --mode validate` on
  the installed `.sample` name fails because Envoy chooses the parser by extension
  (this is what broke r2's harness); say so in pkg-message.
- L4. No rc script validates configuration before start (`envoy --mode validate`,
  `envoy-gateway` has no equivalent); `envoy_gateway.in:46-47` and
  `agent_router.in:26-27` `install -d -o user` without `-g`, so the directories are
  group wheel with mode 0750, and `/var/db/envoy-gateway` then disagrees with the
  plist's `(envoy_gateway,envoy_gateway,0750)` after the first start.
- L5. `USE_GITHUB` in net/envoy-gateway and net/agent-router fetches and extracts
  a GitHub tarball that the Go-module build never uses
  (`work/gateway-1.10.1` is dead weight). Drop it.
- L6. `www/envoy/Makefile:21-25`: `BUILD_DEPENDS= ${FETCH_DEPENDS}` is fine, but
  FETCH_DEPENDS on bazel9, python, yq and linux_base-rl9 exists only because of
  H1; it goes away with the H3 fix.
- L7. net/envoy-ratelimit: the patch moves only the gRPC "Listening" line after
  the bind (verified in the built `src/server/server_impl.go:200-219`); the
  sibling "Listening for debug" (:168) and "Listening for HTTP" (:186) lines are
  still logged before their binds. The managed-service readiness does not depend
  on them. Either fix all three or say in the README why only gRPC.
- L8. agent-router: `Timeout: "1s"` and `FailClosed: true` are literals in
  `patch-cmd_aigw_run.go`. Fail-closed is the right default; the timeout should be
  a flag or come from the configuration, with the default stated in the manual
  text. `aigw download-envoy` remains a network download helper that the package
  never needs (README line 11-12 says so).
- L9. Offline host secrets are read once at start
  (`EG/internal/provider/kubernetes/controller_offline.go:242-260`); regenerating
  certificates needs a service restart. Say so in the README.
- L10. New test files have no license header and unsorted imports; fine for a
  ports patch, wrong if they are ever sent upstream.
- L11. Top-level `README.5BSD` hunk in a0d9043986b ("Envoy stack (work in
  progress) ...") speaks about www/envoy from the gateway commit and is transient
  wording; rewrite at merge.
- L12. pkg-message files are plain text, not UCL; agent-router's `PLIST_FILES`
  assignment sits after the targets. Style only.
- L13. The wasm cache directory comes from `os.UserHomeDir()` with the error
  ignored (`EG/internal/gatewayapi/runner/runner.go:226-227`, upstream). Under
  `daemon -u` for `envoy_gateway`, whether `HOME` is set, and so where `.eg/wasm`
  lands, was not checked. The agent-router wrapper sets `HOME` explicitly.
- L14. Records: the watchdog issue file lacks the third occurrence (section 5);
  the Desktop handoff's top hash table still lists the pre-fix Envoy archive
  `8633f7e0...`; the completion audit says the trees are uncommitted and
  clean-builder r3 is running.

## 3. Answers to the review questions

**Q1 Ports correctness.** www/envoy: not correct as committed (H1-H3, M8, M10);
staging, plist, users/groups, rc script (`daemon -S -T envoy -P pidfile -u user`)
and file modes are fine. A poudriere-style clean build would not work from what
is committed: nothing provides the repository cache in the builder, the fetch
phase would have to execute Bazel, and a second fetch fails. net/envoy-ratelimit:
correct; no user, no rc script, by design. net/envoy-gateway and net/agent-router:
Makefiles, distinfo, plists, samples (`@sample`, 0640 root:agent_router for the
environment file), users/groups and `GO_LDFLAGS` binary paths are correct; the
Go-module ports fetch only through `go:modules` with distinfo, and their builds
need no network. Reaching the network at build time: nothing found in the three Go
ports; www/envoy's `do-build` uses `--repository_disable_download`, so it cannot.
Fetched without a hash recorded in distinfo: the whole Bazel closure and the
cargo-bazel generator (H3). UIDs/GIDs: M9.

**Q2 Patches.**
- www/envoy. `patch-source_common_protobuf_utility.h` removal is complete: the
  built `utility.h` is byte-identical to the distfile, no other patch or build
  flag disables `MessageUtil::validate`, and r3 shows the rebuilt binary rejecting
  the two invalid configurations that the pre-fix archive accepted. The
  io_socket_handle patch is needed (FreeBSD delivers the destination address with
  `IP_RECVDSTADDR` as a `struct in_addr`, not `in_pktinfo`) and correct as read: it
  reads an `in_addr` from a cmsg of that level and type. I did not find an explicit
  `cmsg_len` check against `CMSG_LEN(sizeof(in_addr))` in the patched branch; the
  surrounding upstream code does not check the Linux case either. No test covers
  it. `thr_kill` in signal_thread.cc is correct. The listener patches are no-ops
  (L1). Two fuzz-only patches (L1). datadog, zmsgpack, protoc-gen-validate patches
  are small FreeBSD build fixes; I read them and found nothing wrong, but they are
  only build-proven. Bazel and lock patches: M8.
- net/envoy-gateway and mirrors. Custom host provider loader
  (`controller_offline.go:242-260`): acts only when the provider is Custom and
  host mode; reads `ca.crt`, `tls.crt`, `tls.key` from `paths.CertDir(name)` for
  the fixed generated secret names (no operator-controlled path component), only
  for TLS secrets; a missing or unreadable file is an error
  (`load host secret ns/name: ...`) and nothing is generated in its place (pinned,
  red on revert); no permission check of the files; loaded once (L9). SDS server
  name: host mode uses `localhost`, Kubernetes keeps `envoy-gateway`
  (`TestKubernetesSdsIdentityUnchanged`); the xDS runner patch sets the rate-limit
  cluster's CA path and SNI `localhost` to match the `--local` certificates' SAN.
  `IsRunningOnHost()` is nil-safe for the dereference that follows it
  (`EG/api/v1alpha1/envoygateway_helpers.go:470-474`). Managed rate-limit child:
  start is serialised by a mutex, certificates are stat'ed first, `Close` stops
  Envoy before the child, the child is always reaped, a requested stop is
  distinguished from a failed exit; readiness is not polled by the gateway (Envoy's
  own cluster connect retries cover it; no health gate before routes are
  programmed). Gaps: M1, M2, M3, M6. certgen `--local`: selects the Custom
  provider before generation so `localhost` is in the SANs; writes with
  `WriteDir`; correct. Private files: M4. Loopback binds: M5. Packaged Envoy path:
  set by `-X` ldflags and passed as func-e `EnvoyPath`, which bypasses the
  download; correct.
- net/agent-router. `--rate-limit-redis-url` / `AIGW_RATELIMIT_REDIS_URL`: the
  emitted block is valid YAML through `sigs.k8s.io/yaml`, fail-closed, literal
  timeout (L8). Sonic `mmap` fd -1 patch: correct (FreeBSD requires fd -1 for
  `MAP_ANON`). Validate backport: equal to 1.10.1's `ValidateRedisURL`
  (`netip.ParseAddrPort`, port not 0): accepts only literal IP:port, including
  IPv6 in brackets and non-loopback addresses, and rejects host names; that is
  what upstream accepts, and nothing else gets through that I could construct by
  reading. No test in the port.
- net/envoy-ratelimit: L7.
- Drift between gateway patches and agent-router vendor copies: M7.

**Q3 Security.** TLS verification: not weakened anywhere I read; host mode keeps
mTLS (TLS 1.3, client certificate required) on 18000, 18001 and 18081, with
`REDIS_TLS_SKIP_HOSTNAME_VERIFICATION=false`. Binds wider than loopback: M5 (all
three are upstream behaviour that the patches do not narrow). Secret modes: M4.
Root: none of the services runs as root; rc scripts drop with `daemon -u` and
keep only the daemon(8) supervisor privileged; the agent-router environment file
is sourced after the drop (correct, and the comment says why). Trusting the
environment: M2. Accepting invalid configuration: fixed for Envoy (PGV); the
gateway's dropped runner errors (M1) are the remaining case of "invalid state
accepted". rc.d: pidfiles are daemon(8) supervisor pidfiles in /var/run written
by root (correct); required directories are created in prestart (L4 for the
group); no stop budget for the managed child (M3).

**Q4 Tests and pins.** See sections 4 and 6.

**Q5 Reconstruction.** Confirmed. `GW/recon-20261222/results.txt`: every patch of
envoy-ratelimit (1), envoy-gateway (20) and agent-router (19) is "identical" and
each reconstructed tree is identical to the built tree. `results2.txt`
(www/envoy): 14 patches apply (two with fuzz), all 30 patched files are
sha256-identical to the built WRKSRC, and the trees differ only in `.orig` files,
`SOURCE_VERSION` and the `bazel-*` symlinks. I also spot-compared patched files
myself in both trees. The committed patches reproduce the built sources.

**Q6 Commit hygiene.** All four commits: author and committer Kory Heard, trailer
`Co-Authored-By: Claude <noreply@anthropic.com>` only, no Claude-Session line. No
Bazel output or generated junk is committed (the lock patch is a patch). Each
gateway-branch commit adds its own port, category Makefile line and UID/GID;
order is consistent with RUN_DEPENDS. Only the tips were built as packages
(implementer statement; I did not build). Message accuracy: L2 (www/envoy),
M4/M5/M6 wording (envoy-gateway), M7 wording (agent-router); the ratelimit
message is accurate. READMEs: honest about what is not qualified; overstated on
"private certificate files" (M4) and incomplete on binds (M5).

## 4. Evidence I verified

`GW/runs/envoy-regress-r3` (inputs: `input-envoy-regress-r3.sha256`, the built
packages; red Envoy = archived pre-fix package `8633f7e0...`):

- `ENVOY_REGRESS_PASS` green and red-on-revert for gateway host-SDS, agent
  host-SDS, gateway offline secrets, agent offline secrets. The red binaries are
  built from overlays that revert only the hunk under test, and they fail for the
  right reason (x509 "valid for localhost, not envoy-gateway"; "offline TLS secret
  envoy-gateway/ca.crt differs from installed credentials"; "missing host
  credential must fail without generating a replacement: <nil>").
- `ENVOY_PACKAGES_INSTALL_PASS`.
- PGV pin: green `sample.yaml` exit 0, red exit 0; green `bad-stat-prefix.yaml`
  exit 1, red exit 0; green `bad-port.yaml` exit 1, red exit 0;
  `ENVOY_PGV_PIN_PASS`.
- `ENVOY_REGRESS_ALL_PASS`, `EXTRA_SCRIPT_STATUS=0`, kyua 1/1, `VM_CLEAN`, no
  watchdog line.

r1 failed in the harness (the upstream offline test ran outside its package
directory: `open testdata/custom-resource.yaml: no such file or directory`,
serial.log:613). r2 passed the four pins and the install, then failed on a
harness defect (validated `envoy.yaml.sample` under its `.sample` name) and hit
the rc.shutdown watchdog; VM_NOT_CLEAN.

Pin coverage:

| Behaviour change | Test | Green/red in a guest |
|---|---|---|
| Envoy validates configuration (PGV restored) | harness, two bad configs | yes (r3) |
| Host SDS identity `localhost`, Kubernetes unchanged | sds_identity_test | yes (r3), gateway and agent |
| Offline host secrets from installed files; missing file fails | host_secrets_test | yes (r3), gateway and agent |
| Managed rate-limit lifecycle | ratelimit_lifecycle_test (fakes) | not run |
| certgen `--local` identity | certgen_local_host_test | not run |
| Private file modes 0700/0600 | none | no |
| 18001 loopback bind in host mode | none | no |
| Rate-limit cluster CA path and SNI in host mode | none | no |
| `--rate-limit-redis-url` block emission | none | no |
| Redis URL validate backport (agent vendor) | none in the port | no |
| ratelimit "Listening" after bind | none | no |
| io_socket_handle `in_addr`, `thr_kill` | none | no |
| rc scripts (privilege drop, dirs, stop) | none on final packages | no |

## 5. rc.shutdown watchdog

Issue `/home/koryheard/5bsd-issues/2026-12-22-envoy-spire-guest-cron-shutdown-watchdog.md`
is open and not diagnosed. It lists envoy-spire-sds-r2 and envoy-regress-r2. My
serial-log survey found a third occurrence that the issue does not list:
`GW/runs/envoy-gateway-direct-r1` ("Stopping cron. Waiting for PIDS: 1214.",
then the 90 second watchdog). That is 3 of 24 Envoy-work guest runs; I found 0 in
about 53 runs under `/usr/obj/5BSD-openstack-work/runs` (I did not check that
those guests used the same stage and kernel).

The evidence does not allow saying it is unrelated to the ports: every occurrence
is in a guest carrying this work, and no occurrence has process state. Nothing
implicates the ports' code either: r2 enabled no port rc script and started no
port service, r3 with byte-identical packages shut down cleanly, and the hang
points differ (cron in two runs, after "Writing early boot entropy file" in r2).
The honest statement is "undiagnosed, seen only in these guests, cause unknown".
Also: `vm-provider.sh`'s fatal pattern does not match the watchdog message, so a
run can be VM_CLEAN with it (envoy-spire-sds-r2 was); the regress launcher's own
check for the string must stay until the provider classifies it.

## 6. Unverified claims

- "Would build in a clean ports environment" (www/envoy README.5BSD says this
  still needs qualification; correct): no proof exists (H3).
- BoringSSL / ELF identity: checked by the implementer on the host-built
  artifact only (ELF FreeBSD PIE, base libraries only). Not on a clean-built one.
- "No polling, sleep loops or guessed timeouts" (checklist): 300 s grace and "1s"
  are literals without a stated basis (M3, L8).
- "0700 dir, 0600 files" for the offline loader's inputs (checklist): true only
  for files written through `WriteDir` in the gateway port (M4).
- "Undo/cleanup results checked ... pinned by ratelimit_lifecycle_test": fakes
  only, never run in a guest (M6).
- "Same host-mode patches" in the agent-router vendor copy: M7.
- Earlier smoke runs cited by the completion audit (envoy-basic-uid414-r2,
  envoy-basic-metric-r1, envoy-spire-*, envoy-gateway-native-r1,
  agent-router-native-r1): not checked by me; they predate the final packages and
  did not enable the managed rate-limit service.
- Gateway native rate-limit runtime, Agent Router token budgets (r1-r4 failed or
  timed out per the audit), rc service runtime for envoy_gateway and agent_router:
  unqualified, as the implementer states.
- "Each commit builds": only the tips were built as packages.
- Not checked by me: poudriere's own phase handling (reasoned from bsd.port.mk;
  poudriere is not installed here); every Bazel repository rule's integrity
  attribute; `aspect_tools_telemetry` behaviour; libevent's generated config
  values; `HOME` under `daemon -u` (L13); orphan behaviour by experiment (M3 is
  from reading).

## 7. Evidence required before merge to ports main

Must exist before merge:

1. www/envoy, after H1-H3 are fixed: one build of the committed port from a clean
   environment with an empty Bazel cache and no network after the ports fetch
   phase (the offline clean-builder), then `make fetch` twice and `make checksum`
   succeeding, the package hash recorded, and the ELF/BoringSSL identity check
   repeated on that artifact. The PGV pin rerun on that package.
2. `ratelimit_lifecycle_test` and `certgen_local_host_test` green on fix and red
   on revert in a guest, for the gateway and the agent vendor copy, extended with
   the real-child case and the file-mode assertion (M6, M4).
3. rc service runtime on the final packages in a guest: start, status, stop and
   restart for `envoy`, `envoy_gateway` and `agent_router`; process credentials
   after the drop; directory owners and modes; with the managed rate-limit child
   running, `service stop` and a full guest shutdown complete without the
   rc.shutdown watchdog; child gone after stop.
4. Gateway native rate limiting enabled, as a smoke at least: a route limited by
   the managed service through Redis, the limit observed, and the M1 behaviour
   (child start failure) shown to be what the fix decides.
5. The watchdog: one capture of process state at the watchdog in a disposable
   guest (or a recorded reason why it cannot be reproduced), and the third
   occurrence added to the issue.
6. Branches combined in the M9 order and the packages rebuilt from the combined
   tree (the hashes above stop being the evidence inputs once the code changes).

Can be recorded follow-ups, if the READMEs keep saying "not qualified":

- Agent Router token budgets end to end (owner question Q5).
- Rate-limit service behaviour under load and Redis failure.
- A test for the `IP_RECVDSTADDR` path and for the Redis URL flag emission.
- Two controllers on one host (documented as unsupported).
- The Low items.

## 8. Owner questions

- Q1. MAINTAINER for www/envoy: `kory@5bsd.org` instead of `danfe@FreeBSD.org`?
  (Recommended: yes.)
- Q2. In host mode, should the main xDS listener (18000), controller metrics
  (19001) and the Wasm cache server (18002) bind loopback, or keep upstream's
  wildcard and document it? (Recommended: loopback; the bootstrap already targets
  127.0.0.1.)
- Q3. When the managed rate-limit child cannot start or dies, should
  `envoy-gateway` exit (so rc and the operator see it), or restart the child?
  (Recommended: exit non-zero, as aigw does.)
- Q4. Bazel dependencies for www/envoy: per-file distfiles with distinfo, or one
  5BSD-hosted repository-cache tarball in distinfo? Either needs a place to host
  it.
- Q5. Is the Agent Router token-budget qualification a merge gate, or a recorded
  follow-up with the README stating it is unqualified?

## 9. Verdict

**NOT READY.** Blocking: H1 (www/envoy `post-fetch` extracts, patches and
executes the distfile before `checksum`), H2 (`post-fetch` fails on its second
run; proven), H3 (the Bazel dependency closure and the cargo-bazel generator are
outside distinfo, and no clean or from-scratch build of the committed port
exists). For net/envoy-ratelimit, net/envoy-gateway and net/agent-router there is
no High finding; fix M1-M7 and M9 first, since they change the code and packages
the evidence pass would measure.
