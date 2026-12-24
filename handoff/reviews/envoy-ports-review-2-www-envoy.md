# Envoy ports: code review 2 (www/envoy fix round 1)

Date: 2026-12-23
Reviewer: independent code review (read-only; no Bazel run, build, network fetch
or guest run)

Verdict: **NOT READY**. One new High (N1: the port is locked and tested against
Bazel 9.3.1, but the ports tree it lives in builds Bazel 9.3.3). H1 and H2 are
fixed. H3 is fixed in the port for the repository phase and waits on the build
evidence. The planned host from-scratch build is useful as a rehearsal, but it
cannot stand as review 1 section 7 item 1 as written (N2), and it would not
start today (section 6).

## 1. Scope and what I read

- Tree: `/usr/obj/5BSD-ports-envoy`, branch `www/envoy-current`, tip
  `958c6ededab`, clean (`git status --porcelain` empty). Fix round:
  `dc59d3c1276`, `2d794af69c9`, `2838222863f`, `a2ec69a3a90`, `958c6ededab`
  above the reviewed `5d2b1e164bf`. All five: author Kory Heard, trailer
  `Co-Authored-By` only.
- Read in full at the tip: `Makefile`, `README.5BSD`, `files/bazel-seed.sh`,
  `files/bazel-deps-gen.py`, `files/envoy.in`, `files/pkg-message.in`,
  `files/envoy.yaml.sample`, the fix-round diff of `files/patch-bazel-freebsd`
  and of both socket-handle patches, the head and tail of `Makefile.bazeldeps`,
  `distinfo` and `files/bazel-inputs.manifest`.
- Read: review 1; "Fix round 1" in the implementer checklist; r2 logs
  (port-fetch-1/2/3, port-checksum-1/2, port-makesum-1, port-extract-patch-2,
  offline-fetch-1/2, offtest1/2-audit), `gen/out/urls.tsv`, `executes.tsv`,
  `scratch-build.sh`, `check-build.sh`, `port-make.sh`, `offline-fetch.sh`,
  `qlib.sh`/`q-run.sh`, the queue status lines for envoy-r2-scratch,
  `Mk/bsd.port.mk` patch arguments, `/etc/rc.subr` restart handling,
  `devel/bazel9/Makefile` on this branch, on ports `main` and in
  `/usr/obj/5BSD-ports`.
- Checks I ran (cheap, outside the port trees):
  - `make -V` of EXTRACT_ONLY, PYTHON_CMD, MAKE_JOBS_NUMBER, USES and the
    dependency variables with a scratch WRKDIRPREFIX.
  - manifest vs distinfo vs `Makefile.bazeldeps`: the same 1093 names and the
    same SHA256 values; distinfo has 1094 entries (plus the Envoy tarball);
    committed distinfo is byte-identical to `gen/out/distinfo.makesum`.
  - sha256 of four distfiles in `r2/distfiles` (Go SDK, a Go `.mod`, a registry
    `MODULE.bazel`, a generated GitHub archive): all match distinfo.
  - Extracted the 13 patched files from the checksummed Envoy tarball into my
    scratchpad and applied every `files/patch-*` with `patch` not quiet: every
    hunk "succeeded", no fuzz, no offset message. (The port log cannot show
    this: the framework applies patches with `--quiet` unless PATCH_DEBUG.)

## 2. Findings

### High (blocking)

**N1. Locked and tested with Bazel 9.3.1; the ports tree provides 9.3.3.**
`www/envoy/Makefile:20` (`BUILD_DEPENDS= bazel9>=9.3.1:devel/bazel9`),
`README.5BSD` "Differences from the 1.40.2 dependency set" ("This port uses
Bazel 9.3.1, because that is the Bazel in the ports tree").

- `devel/bazel9` is `DISTVERSION= 9.3.3` on this branch (commit `58a3db0e575`,
  an ancestor of the branch base `53c964413a9`) and on ports `main`
  (`13fcbbe3c7e`) and `origin/main` (`af3bf9827d3`). The host has
  `bazel9-9.3.1` installed on 2026-11-01 from an older tree
  (`/usr/obj/5BSD-ports` is on `k8s/worker-builders` with 9.3.1).
- Every r2 run (lock generation, offline fetch 1 and 2) used the host's 9.3.1.
  The scratch build would too (`port-make.sh` sets `NO_DEPENDS=yes`).
- A clean builder from this tree installs 9.3.3. With `--lockfile_mode=error`,
  a change in the built-in modules between 9.3.1 and 9.3.3 (bazel_tools'
  module dependencies, extension `.bzl` digests) fails the build or asks for
  registry files that are not distfiles; a re-evaluated rules_rust extension
  would run the Linux `cargo-bazel`, which the port no longer provides. I could
  not check which happens: no 9.3.3 dist archive is on the host and I may not
  run Bazel.
- The README sentence is false at the tip and was false at `5d2b1e164bf`.
- Fix: build `devel/bazel9` 9.3.3 from this tree and install it on the build
  host (root; commands below), rerun `r2/offline-fetch.sh` (about a minute of
  analysis) with it.
  - If it passes with the committed lock and distfile list: set
    `BUILD_DEPENDS= bazel9>=9.3.3:devel/bazel9`, correct the README sentence, and
    record `bazel --version` in the build evidence.
  - If it fails: regenerate the lock patch and the list with 9.3.3 (README
    "Changing a dependency"), then rerun the offline fetch twice.
  - Root commands to prepare (the build itself stays unprivileged):

        make -C /usr/obj/5BSD-ports-envoy/devel/bazel9 \
            PORTSDIR=/usr/obj/5BSD-ports-envoy WRKDIRPREFIX=/usr/obj/5BSD-envoy-work/bz933 \
            PACKAGES=/usr/obj/5BSD-envoy-work/bz933/pkg BATCH=yes package
        # as root:
        pkg add /usr/obj/5BSD-envoy-work/bz933/pkg/All/bazel9-9.3.3*.pkg

    (Replacing the host's bazel9 affects other sessions that build with it; the
    owner decides. A second Bazel in a private prefix for this check is the
    alternative.)

### Medium

**N2. The planned host build is not the clean, network-less build of review 1
section 7 item 1.** `r2/scratch-build.sh`, `r2/port-make.sh`.

- `NO_DEPENDS=yes`: the declared `BUILD_DEPENDS` are not installed or checked.
  `go-yq` is not installed on the host; the build uses
  `BAZEL_YQ_BIN=/usr/obj/5BSD-envoy-work/toolbin/yq`, a locally built yq, not
  the port's dependency. Bazel is 9.3.1 (N1).
- Build actions get `PATH=${LOCALBASE}/bin:/bin:/usr/bin`
  (`Makefile:99-100`), so any host program is usable by an action; a missing
  BUILD_DEPENDS (for example cmake, gmake or ninja through rules_foreign_cc,
  which is in the closure without built tools) would not show on this host.
- The dead proxies reach repository rules (proven: `HTTPS_PROXY=http://127.0.0.1:1`
  in 18 execute events of offtest1) but not build actions: Bazel passes actions
  only the `--action_env` variables. The host has network. The script header
  says this; the evidence record must too.
- Fix: run item 1 where only this tree's packages for the declared
  BUILD_DEPENDS are installed and no network interface exists (the offline
  guest clean-builder), with `bazel --version` and `pkg query '%n %v'` of the
  dependencies recorded. The host build can run first as a rehearsal of
  duration, disk use, plist and the identity checks; call it that in the
  records.

### Low

- **L-a. README "Prebuilt programs in the closure" is incomplete.**
  `README.5BSD` lists the Go SDK and `cargo-bazel` and says "The other prebuilt
  objects are test data". Also prebuilt: `antlr-4.13.2-complete.jar`
  (www.antlr.org; ANTLR's tool, run by cel-cpp's parser generation if that
  target is in the graph), `java_tools-v21.0.zip` (prebuilt JARs such as
  JavaBuilder and turbine), and the Kotlin compiler in
  `rules_kotlin-v2.3.20.tar.gz`. Fix: list them and say which ones the build
  runs (the scratch build's execution log can show it).
- **L-b. Java is used but not declared.** `Makefile:78,89` hard-code
  `${LOCALBASE}/openjdk21`; the port gets it only through bazel9's
  `USES=java`. Fix: `USE_JAVA=yes` (or `USES=java:build`) with
  `JAVA_VERSION=21`, and `${JAVA_HOME}` in both places.
- **L-c. `service envoy configtest` needs `envoy_enable=YES`.** rc.subr refuses
  extra commands of a disabled service ("Cannot 'configtest' envoy...").
  `pkg-message.in` and README tell the user to validate before enabling. Fix:
  say `service envoy oneconfigtest` for a service not yet enabled.
- **L-d. README "Changing a dependency" names the wrong trigger.** "After any
  change to `files/patch-bazel-freebsd`" should be "any patch that changes
  `MODULE.bazel` or `bazel/freebsd/`": `patch-datadog-freebsd`,
  `patch-protoc-gen-validate-freebsd` and `patch-zmsgpack-freebsd` also edit
  `MODULE.bazel`. Step 1 already applies all of them.
- **L-e. c-ares bump has no stated reason** (remainder of M8). README says the
  original reason was not recorded. 1.34.6 is, as far as I know, a security
  release over 1.34.5 (CVE-2025-62408); if that is the reason, verify and say
  so, or return to upstream's `1.34.6.bcr.1`.
- **L-f. rc configtest command line is re-parsed by a shell.**
  `files/envoy.in:58-59`: `envoy_config` is put inside single quotes and
  `envoy_flags` unquoted into the `su -c` string, so a path containing `'` or
  flags with shell quoting validate differently from what `daemon` runs. Low
  risk (root sets both); acceptable if noted in the comment.
- **L-g. H1 refusal shown only for a missing entry.** `port-fetch-1.log`
  refuses a distfile absent from distinfo. A substituted file (one small
  distfile altered in a scratch DISTDIR copy: `make checksum` fails, and
  `bazel-seed.sh` alone also refuses it) would show the property review 1
  asked about. Optional, cheap, no network.

### Nits

- `Makefile:72` comment: true (v8 is fetched and extracted), fine.
- `distinfo` TIMESTAMP is 2026-12-21 although makesum ran on 12-22; framework
  output, harmless.
- `scratch-build.sh` gives `q_build` an expectation of 5400 s for a build of
  about 12 h; the board will show it overdue. `expect` is informational only
  (`q-run.sh`), so nothing is killed.

## 3. Answers to the review questions

**Q1 (H1, order).** `fetch` (no port hook) -> `checksum` (all 1094 files,
`_EXTRACT_SEQ` before `do-extract`) -> `do-extract` (`EXTRACT_ONLY` = the Envoy
tarball only) -> `post-extract` (writes `SOURCE_VERSION`; runs
`files/bazel-seed.sh` from FILESDIR, port code that re-hashes each distfile
against the manifest and copies it; it executes nothing from a distfile) ->
`patch` + `post-patch` (`sed` of `%%PYTHON_CMD%%`) -> `do-build` (Bazel). The
other targets are `pre-clean`, `do-install` and `post-install-DOCS-on`.
`Makefile.bazeldeps` defines only `MASTER_SITES`/`DISTFILES`. Nothing from a
distfile runs before `checksum`. Fixed.

**Q2 (H2).** No fetch hook remains, so fetch, checksum and makesum are the
framework's own and repeatable. Logs agree: fetch rc 0 from an empty DISTDIR
(port-fetch-2) and again (port-fetch-3, no downloads), checksum rc 0 twice,
makesum rc 0. `bazel-seed.sh` runs once per extract cookie into a fresh WRKDIR.
Fixed.

**Q3 (H3).**
- Closure: for Bazel 9.3.1, complete for the repository phase of
  `//source/exe:envoy-static`. The offline fetches ran loading and analysis
  ("Analyzed target ... 1356 packages loaded, 47280 targets configured"), so
  toolchain repositories were resolved too, in a fresh output root and HOME,
  with the downloader disabled. Every download event carried a checksum
  (generator refuses one without). For 9.3.3: unknown (N1).
- Network outside Bazel's downloader, repository phase: `executes.tsv` (the
  networked generator run) lists 21 programs: `java -XshowSettings`, the
  telemetry `curl`, and gazelle (`go run`, `go build`, `fetch_repo`,
  `gazelle`). No pip, npm, cargo, wget or other curl. The offline audit has
  no curl (DO_NOT_TRACK works) and `GOPROXY=file://...` in all 20 gazelle
  events; gazelle sets `GOSUMDB=off` and `GOTOOLCHAIN=local`, and the proxy
  list has no `direct`, so Go cannot fall back to the network. Sound.
- No toolchain binaries are fetched for rules_rust, toolchains_llvm,
  rules_nodejs, emsdk or rules_foreign_cc: only their rule archives (no
  static.rust-lang.org, llvm-project, nodejs, pypi, cmake or ninja URLs).
- Build actions: not covered by any repository-phase evidence, and there is no
  network sandbox for actions on FreeBSD. Only a build with no network
  interface proves this (N2).
- `--repository_disable_download` and `--lockfile_mode=error` are set in
  `do-build`.
- Go SDK: `go1.27.3.freebsd-amd64.tar.gz` from dl.google.com, 70293305 bytes,
  in distinfo, and its sha256 is also pinned in `patch-bazel-freebsd`.
  Acceptable: lang/go itself bootstraps from a prebuilt Go. Using the ports Go
  through rules_go's host or local SDK would drop a prebuilt executable and
  70 MB; owner question.
- The 40 generated GitHub archives: same trust class as any `USE_GITHUB`
  distfile; a changed byte stream fails `checksum` and is never used. Not
  blocking. A 5BSD distfile mirror as `MASTER_SITE_BACKUP` would remove the
  availability risk; owner question Q4 stays open only for hosting.

**Q4 (status of review 1 findings).** Table in section 4.

**Q5 (new problems).** N1, L-a to L-g. No absolute `/usr/obj` or home paths,
no `python3.12` in the port (`PYTHON_CMD` everywhere; the rules_python patch
no longer falls back to `which("python3")`). `bazel-seed.sh` is `set -eu`,
quotes its paths, fails on a missing file or a wrong hash, copies rather than
links, and writes only under WRKDIR. Plist unchanged and fine (rc script via
`USE_RC_SUBR`, `@sample`, PORTDOCS). rc script: `restart_precmd` is honoured by
rc.subr (`_run_rc_precmd || return 1` before the stop), so a bad configuration
leaves a running service up; start validates again after a successful restart
check (twice in total, harmless); `forcestart` bypasses the check, as rc.subr
intends; the validate runs as `envoy_user` through `su -m`, which works with a
nologin shell. `MAKE_JOBS_NUMBER` is 16, all logical CPUs.

**Q6 (tomorrow's from-scratch build).** See section 6.

## 4. Status of review 1 findings (www/envoy)

| Finding | Status | Note |
|---|---|---|
| H1 distfile code before checksum | fixed | Q1 |
| H2 fetch not idempotent | fixed | Q2, logs |
| H3 closure outside distinfo, no clean build | partly | code fixed and offline repository phase shown with 9.3.1; clean build pending; N1, N2 |
| M8 dependency set, Python path, telemetry | partly | table, regeneration recipe, PYTHON_CMD, telemetry disabled and explained; c-ares reason missing (L-e); Bazel sentence wrong (N1) |
| M10 MAINTAINER | fixed | `kory@5bsd.org` |
| L1 no-op and fuzz patches | fixed | five deleted; my own apply: no fuzz, no offset |
| L2 commit message | fixed | stated in `2d794af69c9` |
| L3 sample bind, `.sample` validate | fixed | loopback; pkg-message and README explain |
| L4 rc validate (www/envoy part) | fixed | start and restart; not yet run in a guest |
| L6 FETCH_DEPENDS | fixed | removed; linux_base no longer needed |

## 5. Owner questions

- Q4 (from review 1, narrowed): where to host a distfile mirror for the 1093
  Bazel distfiles (at least the 40 generated archives), used as
  `MASTER_SITE_BACKUP`? Recommended: accept the upstream URLs now, add the
  mirror when a 5BSD distfile host exists.
- Q6. Prebuilt Go SDK from dl.google.com, or the ports Go through rules_go's
  host/local SDK? Recommended: accept the prebuilt for this update, record it
  (it is), revisit with the next Envoy update.
- Q7. Bazel pin policy: `bazel9>=9.3.3` (follow the tree, regenerate when it
  breaks) or an exact version check? Recommended: `>=` the version the lock was
  made with, plus the offline fetch rerun whenever devel/bazel9 moves.

## 6. Before tomorrow's from-scratch build

As of 2026-12-23 these stop `r2/scratch-build.sh` or make its result weaker:

1. `r2/build-1` already exists (left by the cancelled 01:56 queue run, empty
   `build.log`); the script refuses with `q_fail input "... exists"`. Move it
   aside or delete it (no evidence in it).
2. `/usr/obj` has 28 GB free (`df`, zroot/ROOT/default), not 42 GB; `job.sh`
   requires 54 GB and exits 75. About 26 GB must be freed first, without
   deleting run directories that records cite.
3. N1 first: with the host's 9.3.1 the result does not describe what this tree
   builds.
4. N2: whatever the host build shows, record it as a rehearsal; item 1 is the
   clean, network-less build.

Expected to work: the scripts quote their paths, check the tree is clean and
unchanged, `check-build.sh` verifies origin, version, no runtime dependencies,
the account script, FreeBSD ELF, no shared libssl/libcrypto, a BoringSSL
string, and records the package and binary hashes.

## 7. Verdict

**NOT READY.** Blocking: N1 (Bazel 9.3.3 in the tree vs 9.3.1 for the lock,
the closure and every run). Fix N1 (rebuild Bazel from the tree, rerun the
offline fetch, adjust BUILD_DEPENDS and the README, regenerate if needed), and
record the host build as a rehearsal (N2). A re-check after that is short if
the offline fetch passes unchanged under 9.3.3. The Low items can go in the
same commit or wait for the evidence pass.
