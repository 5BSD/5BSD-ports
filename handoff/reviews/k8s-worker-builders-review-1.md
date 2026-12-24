# Review 1: k8s/worker-builders (9dc6344af31..61e24bcbc7d)

Read-only review of /usr/obj/5BSD-ports, commits 5b24ec68ff4 and 61e24bcbc7d.
Checks run: test-worker-packages.py (27/27 OK), and the builder gate/flow tests
(conmon gates 7, ocijail user gates 6, cni 7, conmon flow 7, ocijail flow OK).
Nothing was built; the C++ resource test was not compiled.

Verdict: NOT READY (one blocker, B1).

## Findings, ranked

### B1 (blocker) Tools/5bsd-cloud/ocijail-update-resources-test.cpp was not imported; the ocijail builder's marker cannot match
- build-ocijail-package.py:160 requires `PASS 63 resource validation cases (no jail syscalls)`.
  It compiles Tools/5bsd-cloud/ocijail-update-resources-test.cpp (line ~153).
- The r2 checkout (de93e71322f) has that file modified (` M`, uncommitted); the branch
  carries the older committed version (fba9a398d9e). The commit 2 message says it imports the
  *untracked* files, so the modified tracked file was left behind.
- The r2 version counts 63 checks (committed version: 51 by my count: 5+3+30+1+4+1+1+6).
  The 63 comes only from the r2 edits (+2 for the quota/period/mems create checks, +10
  rejected create configs).
- Worse, the committed test no longer matches the port patch
  (sysutils/ocijail/files/patch-ocijail_update_resources.h, create_cpu_mask, 089623d6671).
  Its first create loop expects `{"linux":{"resources":{"cpu":null}}}` to return nullopt,
  but the patch throws "unsupported OCI create resource: cpu" for a non-object cpu section
  (the r2 version moved that case to the throwing list). So on this branch the builder's
  `resource-test` step fails (uncaught exception, no marker) at the first build. It fails
  closed, so no false pass, but the builder is unusable.
- The r2 version of the test agrees with the current patch by reading (quota -1, period
  100000, shares 2, mems "" accepted; others throw); I did not compile it.
- test-ocijail-builder-flow.py:60 writes the marker itself under mocks, so the 63 is
  never checked against the real test. That is why the 27/12 test claims do not catch this.
- Fix: commit the r2 ocijail-update-resources-test.cpp (byte for byte), then compile and
  run it once against the patched source and confirm "PASS 63". Add a flow-test check that
  counts checks in the committed file or a comment tying marker to file.

### M1 (medium) Commit 2 ships three builders whose pinned port state is not on this branch
- r2 also has uncommitted PORTREVISION bumps (conmon 11->14, ocijail 13->15, cni, kubelet,
  cri-o) and many untracked patches that exist on this branch only partly. I confirmed the
  conmon patches `patch-zzzz-pid-map` and `patch-zzzzz-passthrough-readers`, and the ocijail
  `patch-zzzzzzzzzz-user-null*` are tracked here (so the gates can run), but
  `patch-zzz-sig-atomic-log` (conmon) and all the cni `patch-zzz*` files and the newer
  cri-o patches are r2-only. conmon's terminal gates (passthrough readers, attach) and
  the CNI builder's `--expected-portrevision` are therefore tied to a port tree that is not
  this one; a run on this branch builds an older port than the one the gates were written
  for. Not a defect in the builders, but the commit message should say which port revisions
  the builders were validated against, and no build report from r2 can be fresh here.
- conmon gate patch consistency: pid-map patch is present and defines src/pid_map.h
  (required by source_pins at build-conmon-package.py:~38); gates look consistent.

### L1 (low) build-cni-package.py does not pin the fetch command or DISTDIR
- build-cni-package.py `base` list (~line 80) omits `FETCH_CMD=/usr/bin/false` and
  `DISTDIR`, unlike the conmon/ocijail builders. `checksum` can reach the network if the
  distfile is absent; GOPROXY=off covers go modules only. Also no `INSTALL_AS_USER`.
  Fails closed on checksum mismatch, but violates the "no network" intent.

### L2 (low) symlink check after resolve is dead code
- build-ocijail-package.py:~87 `ports.is_symlink()` runs on the already resolved path; same
  pattern in conmon (no check at all). port_inputs() itself refuses a symlinked port
  top level only for children; `root` comes from `__file__`. Harmless in practice.

### L3 (low) Docs
- README/STATUS.kubernetes do not mention the new builders (r2 modifies them; not imported).

## Commit 1 (5b24ec68ff4): READY

- worker_package_build_provenance.py:35-50. Determinism: keys are relative paths, values
  SHA-256 of content, built from `sorted(paths)` and compared as dicts, so order is stable.
- Refusal: any symlink under files/ (including a symlinked directory; rglob does not follow
  them and `is_symlink` is checked first) raises; FIFOs/sockets/devices raise
  "unsupported special worker port input"; other top-level directories are still rejected;
  a symlinked `files` itself is caught by the top-level loop. Escapes are therefore not
  possible (no symlink is followed). Empty directories are ignored (not hashed); acceptable.
- Existing reports: for a flat port the set of paths and keys is identical to before (the
  removed branch only fired for nested directories), so input hashes of flat ports do not
  change and existing build reports stay fresh. Matches build-kubelet-package.py line 41
  (`rglob('*')` of files/, key `relative_to(port)`), except the kubelet builder follows
  symlinked files (is_file is true for them) where the verifier refuses; a port with a
  symlink in files/ would fail verification, which is the safe direction.
- Tests: two new cases (nested hashing + sort + change detection; symlink and FIFO in
  nested dir). 27/27 verified by me. Gaps (low): no test pinning that a flat port's map is
  byte-identical to the old algorithm; no symlinked-directory case.

## Commit 2 (61e24bcbc7d), other checks

- Byte identity: all 15 added files are identical (cmp) to the r2 checkout paths. The two
  README-like r2 files were not copied. No unrelated or secret files: only builders, gate
  runtimes/tests; no home-directory paths (HOME is set to the work dir), no sudo, no network
  fetchers (conmon/ocijail FETCH_CMD=/usr/bin/false, GOPROXY=off), umask 077, work dir must
  not exist and must be under /usr/obj, exclusive-create (`xb`) logs, port_inputs re-checked
  before every step, builder and gate files snapshotted and pinned, package payload compared
  to staged binary. Fail-closed freshness is sound. `nice -n 20` raises no privilege.
- Marker checks: conmon markers match gate output names (terminal gate prints the six
  PASS lines; pid-map markers come from the C tests); ocijail user-gate markers match.
  Only the 63 marker is wrong (B1).
- Commit messages: both end with exactly `Co-Authored-By: Claude Sonnet 5.5
  <noreply@anthropic.com>`; no Claude-Session line.

---

# Round 2 (9dc6344af31..a1728748fbc)

Read-only. Python test files re-run (not builds): test-worker-packages 29 OK,
test-kubelet-package 11 OK, cni 7, conmon gates 7, ocijail user gates 6. The ocijail C++
test was not compiled by me; run 16b/16c dirs not touched.

Verdict: READY, with the open items below recorded.

## B1 resolved
- bd5b41c3364: Tools/5bsd-cloud/ocijail-update-resources-test.cpp is now `cmp`-identical to
  the r2 checkout's file. Its 63 checks agree with the marker at build-ocijail-package.py:160
  by my earlier count (51 + 12), and by reading it matches create_cpu_mask in the current
  patch (cpu:null throws, empty memory skipped, shares 2 / quota -1 / period 100000 neutral).
- Not shown by a run: the compile and "PASS 63" are claimed only by the commit text. The
  ocijail builder report on this branch is still "recorded with the run that follows".
  Confirm that report before relying on it.
- Residual evidence: an untracked 12 MB `Tools/5bsd-cloud/resource-validation.core`
  (15:06, a minute before bd5b41c3364) is in the checkout, consistent with the old test
  aborting against the new patch as I found. It is not ignored by .gitignore: delete it
  and do not `git add -A`.

## M1 resolved
- 60eb0482230's message names r2's validated revisions (conmon 14, ocijail 15, CNI 45) and
  this branch's (conmon 16, ocijail 26, CNI 73); Makefiles confirm 16/26/73. It states
  r2-only patches are absent. Claims that the conmon and CNI builds pass here are the
  author's; I did not re-run them.

## Low items from round 1
- CNI builder: DISTDIR, FETCH_CMD=/usr/bin/false and INSTALL_AS_USER added
  (build-cni-package.py:82-87). Fixed.
- ocijail builder: `args.ports.is_symlink()` now tested before resolve(). Fixed. (conmon
  builder still has no such check; low, unchanged.)
- New port_inputs tests: flat-port map equals the previous algorithm (reimplemented inline,
  includes the `work/` skip and a top-level file); symlinked directory under files/ is
  refused. Both would fail on a broken implementation (a changed key scheme or a
  followed/ignored symlinked dir breaks them; the symlinked dir is caught in the rglob
  branch, not the top-level one, so the test exercises the new code).

## a1728748fbc kubelet builder: gate not weakened
- Same package list (steps at build-kubelet-package.py:156-158 unchanged: cadvisor and cm
  with CADVISOR_TESTS / POLICY_TESTS; cm-subtree as before). verify_go_tests still runs on
  every package step with `required` (line ~200), still raises on missing/skipped/failed/
  unfinished tests. The -run filter is POLICY_TEST_PATTERN passed as a single argv element,
  so no shell escaping is needed; the old policy_test_flag has no remaining use anywhere
  (grep clean; its test and the shlex import are removed).
- Offline env (go_test_env): GOPROXY=off, GOTOOLCHAIN=local, `-mod=vendor`, private
  HOME/TMPDIR/GOCACHE under the work dir, CGO flags as the cm-subtree step already used.
  The temp dir is created per step and cleaned in `finally`. Source tree must be exactly one
  kubernetes-*/go.mod after `patch`, else fail.
- Behaviour changes worth knowing (not defects): cadvisor and policy now run from the
  patched source tree under the builder's env, not the port recipe's env, and `go test`
  argv has no GO_TESTFLAGS from the port. Cadvisor runs unfiltered (whole package) as
  before.
- Tests: new tests check argv shape, no GO_TEST* args, filter exactness, env, and that the
  port's do-test output (cm only) fails the cadvisor gate, plus missing/skipped tests fail
  closed. They test the helper and the verifier, not the main() loop, so a main() that
  stopped calling go_test_command would not be caught. Low. One assertion is tautological:
  test-kubelet-package.py cadvisor test compares `[-3:]` of both sides for the serial
  command; it does not check `-p=1 -parallel=1` really appear. Low.

## Open (low, non-blocking)
- Remove resource-validation.core; confirm the ocijail builder run on this branch passes.
- Commit messages round 2: all three end only with the Co-Authored-By Sonnet 5.5 line; no
  Claude-Session line.

---

# Round 3 (a1728748fbc..171f106bc10)

Read-only. Python tests re-run: test-kubelet-package 13, test-build-cni-package 7,
test-worker-packages 29, conmon gates 7, all OK. No builds, run16* dirs only read.

Verdict: READY.

## d62eb762774 and 171f106bc10
- Skip is exactly one anchored name: `SUBTREE_SKIP_PATTERN = '^TestFreeBSDStaticCPUAdmissionToJailAffinity$'`
  (build-kubelet-package.py:~29), passed as `-skip <pattern>` only when
  `label == 'test-cm-subtree'` (main(), go_test_command skip=). Cadvisor and policy argv
  carry no -skip; the new test asserts this. The name is defined in one port patch only
  (patch-...-static-cpu-manager), so the skip hits no other package.
- Basis checks out: the enforcement plan (kubernetes-enforcement-plan-2026-12-05.md line 20
  "kubelet rejects `static`", line 48 E5 "Remove the fail-closed gates only here") and
  validateFreeBSDResourcePolicies (rejects reservedSystemCPUs and non-none CPU policy) contradict
  a test that admits static CPU. Port code unchanged by these commits. Code comments name
  E5 and tell the reader to restore the test and drop the flag then.
- Policy gate: POLICY_TESTS and POLICY_TEST_PATTERN drop only the one E5 test; the other two
  stay required and verify_go_tests is unchanged. Since the test is now excluded in both
  gates, there is no run of it at all until E5: this is an accepted coverage reduction,
  recorded here. Mitigation to consider (low): a note in STATUS or the plan row for E5 that the
  gate list needs restoring, since nothing fails when E5 lands and the test stays off.
- Subtree verifier: verify_go_subtree now fails on any `skip` event with a Test field whose
  name is not in `allowed_skips`; main() passes none, so the allowed set is empty. Package
  level skips (no Test field, i.e. packages without test files) are only reported, as
  before. `go test -skip` produces no events for skipped-by-flag tests, so the staged test
  is neither a skip event nor a pass; nothing else is excluded because the regex is
  anchored and top-level names must match fully.
- Residual (low, pre-existing): the subtree step requires no specific tests or packages, only
  at least one passing package and no fail events, so a test that silently disappears is
  not detected there (the cadvisor/policy steps cover their own named sets). Allowed skips
  are matched by bare test name, not package-qualified; irrelevant with the empty set.
  A subtest skip (e.g. TestX/sub) also fails the gate (stricter, intended).
- Tests: the new tests pin the exact flag and its placement, `-skip` appearing once and only
  on the subtree command, the exact POLICY_TESTS/pattern, that an unlisted skipped test
  fails with and without the E5 name allowed, and that a no-test-files package is only
  reported. Each would fail on a broken implementation (wrong pattern, unanchored,
  extra -skip, restored list). The earlier allowed-skip test was updated to pass its
  allowed set explicitly. One round-2 weakness remains: no test drives main().
- Trailers: both commits end only with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`;
  no Claude-Session line.

## Report freshness against the final tree (171f106bc10)
Compared each report's `port_inputs` with port_inputs() of the current port directory
(no rebuild). All match exactly: run16-cni PASS, run16-conmon PASS, run16-kubeadm PASS,
run16b-cni PASS, run16b-conmon PASS, run16b-ocijail PASS, run16e-kubelet PASS: FRESH.
run16-kubelet, run16c-kubelet, run16d-kubelet (FAIL) and run16-ocijail (FAIL) are also
input-fresh but are failures, not usable receipts. Freshness covers port inputs only, not
the builder: run16e-kubelet's recorded builder_sha256 predates the Tools changes of this
round (its result is still valid for the port; the subtree gate then did not skip the E5
test, so a 16e PASS predates the staging, and it is worth confirming how 16e passed the
subtree step before relying on it, since the policy test could not pass).

# Round 4: 171f106bc10..9ccf9679ba5 (942dd174183, 9ccf9679ba5)

Verdict: READY, with the low items below (none blocks). Record contents were not reviewed.

## 942dd174183 gate import
- `cmp` of crio_full_source_gate.py and test-crio-full-source-gate.py against /home/koryheard/k8s-crio-gate-extra-tags-r1/: identical. Gate sha256 2158745f... matches the message. The diff against 171f106bc10 is the 4-line gate change and the new test only.
- extra_tags: verify_tiers (called from qualify before any command) accepts only an absent field or exactly `['criostats_test']` (list equality: [], ['test'], reordered, duplicated, a string and None all raise). The tags are base tags + that one tag; it only adds build-constrained test files. The `-run` regex, target, vendor mode and source tree hash are unchanged, and tiers sit in the hash-pinned review record.
- A tier cannot pass without its tests executing: verify_go is unchanged and still requires, per required test, a `run` and a `pass` event and no `skip`, plus a passing package and no fail event. The tag does not touch it.
- Tests: 11/11 run here and pass. The new test would fail on a broken implementation (widened allowlist, replaced base tags, tag applied to every tier, or the tag missing for the tier that asks). It drives a simulated go through qualify and checks both command strings exactly. Not covered: a tagged tier whose required test never ran (covered by the older verify_go tests).

## 9ccf9679ba5 prepare-crio-package-db.py
Safety (checked by reading; the tool was not run):
- No package scripts: `register -t -M manifest` and `unregister -f -y` edit the private database only; nothing is installed. Host pkg database untouched (`-o PKG_DBDIR=work/db`). No root needed (INSTALL_AS_USER). No home paths: every input and the work dir must resolve under /usr/obj. It refuses an existing work dir and a receipt that is not PASS or whose hash differs from the source database. Package files are sha256-pinned and names and origins are checked against the manifest. The commit text states "dependency metadata only, no guest run", and the receipt `scope` says metadata only, no host installation, no package scripts.
- Python tests: 5/5 pass (3 gate cases, 2 tool cases).
- Existing receipt /usr/obj/5BSD-k8sbase-crio66-db-r1/result.json: PASS, database_sha256 3e1e4c0d16c8..., source receipt/database hashes recorded, ten pkg commands all exit 0 (including `check -d -n`), WAL absent in db. Package hashes in the receipt are recorded.

Findings:
1. (low) "no symlink following" is not met: `shutil.copytree(source, work/'db')` defaults to symlinks=False, so a symlink inside the snapshot directory would be dereferenced and copied. The snapshot is the reviewed r15/r14 directory (only local.sqlite), so no exposure now; pass `symlinks=True` or refuse non-regular entries.
2. (low) Check/use gap: the package is hashed up front but `tar -xOf path +MANIFEST` re-reads the path later. A swap between the two is possible only by a writer under /usr/obj. Read the bytes once, hash those bytes, and extract from them.
3. (low, honesty) The receipt does not say "registered from manifests, not guest-built" in so many words, and has no `limitations` list like r53's. The consumer's gate (result==PASS and database_sha256) cannot tell this receipt from a guest-verified one. Add a `limitations` field: manifest-registered, no payload or file-list check, no guest, no table comparison.

## Does a manifest-registered database satisfy the builder's dependency intent
- package_runtime_dependencies.py only compares CRI-O's package manifest `deps` to the declared RUN_DEPENDS (name present, origin equal, version non-empty, `pkg version -t` >= minimum). A built CRI-O takes those from the database records that NO_DEPENDS leaves it to read, so the replaced records with current versions satisfy exactly that gate. The empty-list case still fails closed (now pinned by test).
- It is weaker than r53's receipt: r53 came from a guest install of verified archives, with a full-table comparison and 20 dependency edges compared, and states its limitations. Here nothing is installed and no file list or payload is checked. `pkg check -d` (`-n`) confirms a dependency record exists, not version satisfaction. conmon's `glib` dependency is checked only for presence in the copied snapshot. Reverse dependencies from other records on the unregistered names are not re-examined. Acceptable because the database feeds metadata to a package build only, and the gate's docstring already says it is a metadata gate, not proof that payloads work; but the receipt must not be read as r53-grade (finding 3). Runtime qualification stays with the guest run.

## Tests
- Gate: 11/11, discriminating as above.
- DB tool: refusal tests (parse shapes, other-database receipt, hash mismatch, duplicate, existing work dir, outside /usr/obj) assert both SystemExit and no work dir created; they would fail on a tool that skipped those checks. The dependency-gate tests would fail on a gate that tolerates an empty or partial list. Not covered: the success path (register/unregister, version mismatch, WAL checkpoint), an identity mismatch in the manifest, the non-PASS parent receipt, symlinks. `test_all_four_pass` patches the version comparison, so it pins the logic, not pkg.

## Trailers
Both commits end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` only; no Claude-Session line.

# Round 5: cri-o _66 record (ports ce2e4cc103c, ab7713832d3; record r4, database r2, replay r2)

Reviewer: independent, read-only on the subject. Scratch (not the subject): /usr/obj/5BSD-review-crio66-r5 (copy of the replay tree, Go cache, mutation copies, logs). Nothing in /usr/obj/5BSD-ports, the record, the database or the replay was written.

Verdict: READY. The record may be used for the build. No blocker, no medium that changes the answer. Items 1-3 below are for the owner's attention; the rest are low.

## Checked and found true (recomputed, not taken from the author)
- Record sha256 c7c1189e...972 matches. status SOURCE_ONLY_NOT_COMPILED_NOT_RUN, revision 66, `make -V PORTREVISION` = 66, port version 1.37.0.g20260806, workspace_presence go.work/go.work.sum both false.
- source_files: own lstat/O_NOFOLLOW walk of the replay tree (no symlink followed): 10,108 entries by my walk, 10,107 in the record, the one extra is the work-dir self-symlink `cri-o-ae93.../cri-o-ae93...` -> itself, which the gate skips by design (`p.parent==root and d==root.name and resolve()==root`). All 10,107 others match name and sha256; no hash differs. Both real symlinks (`test/testdata/policies/{restrictive,unrestrictive}.json`) are recorded as `{symlink: target}` with the relative target, not followed. No special files. The r53 pitfall (symlinks followed) is not present. `.orig` files (10 under vendor, from patch) and .git are excluded by the gate and by the record alike.
- Pitfall that stays (low): the self-symlink skip needs the directory to be named as the record's root and the link to resolve to the root. In a copy under another name the gate raises "external source symlink"/"full source input mismatch" (hit it in my copy; fixed by naming the copy the same and re-pointing the link). The real build's fresh work dir has the same layout as the replay, so it is fine, and the failure mode is fail-closed.
- port_inputs: 213 files under sysutils/cri-o (only subdirectory: files/), no symlinks; my hashes equal the record exactly, none extra, none missing. The port tree is clean at HEAD ab7713832d3 on k8s/worker-builders.
- build_inputs: builder.verify_build_inputs() passes against the real ports, database and distfile dir (Mk 211 files, Templates 32, one distfile). go.mk pin equals the current Mk/Uses/go.mk. The three helper hashes equal the current files (ab77 does not touch the builder, gate or dependency helper, so the pins did not move). Distfile sha256 907807ef... and size 21798396 equal distinfo; GH_TAGNAME ae934645... equals the source directory name.
- Counts: 55 tiers (44 kept/trimmed from r53, 11 new `m66-*`), every tier has non-empty required_tests, run, target, package.

## (3) The test-only patch (ce2e4cc103c)
- The patch (sha256 2ac70b42...) is byte-identical to the integration checkout's and to the r53 record's pin. It has one file header pair: `server/image_platform_lifecycle_freebsd_test.go`, three hunks, all inside that test file. A Go `_test.go` file is never part of `go build`, so crio, its stage and the package are unchanged by it; the PLIST is two files (bin/crio, the sample). distinfo and Makefile unchanged in the commit (1 file, +67). Not bumping PORTREVISION is correct: no _66 package has been built or published anywhere under /usr/obj, so there is no ambiguity about which tree "_66" means either. The port's own history shows test-only patches have not been tied to bumps; FreeBSD ports practice also does not bump for non-installed changes. The AGENTS.md rules say nothing that requires one.
- The patch is applied in the replay (new strings present at lines 164/174 of the replayed test) and the tiers that run it pass (see 4).

## (4) Tiers
- All 55 tiers executed through the gate's own `qualify()` against a copy of the replay tree (new scratch dir, `lockf /usr/obj/5BSD-heavy-build.lock`, nice 20, 16 CPUs, new Go cache, record hash pinned): "ALL TIERS PASS 55". The gate's verify_go requires a run and a pass event per named test and refuses skips; verify_source ran before and after every tier on the copy. Spot checks of the raw reports: m66-pod-resource-update Ginkgo 12 passed of 12 that match the focus (230 filtered out, none skipped); m66-empty-status 10 run/10 pass; m66-ocicni 19/19; m66-cpu-stats-tagged 6/6 (tag criostats_test).
- The two deliberate exclusions, run by hand: `TestPortsSampleConfig` with CRIO_PORTS_SAMPLE=files/crio.conf.sample PASS; the Linux cross-compile `-c` of ./server PASS (binary built, not run).
- Dropped/trimmed r53 tests: every test name removed from an r53 tier (about 105 names, 12 tiers dropped, 14 trimmed) is absent from the whole replay tree by grep, with any build tags. Nothing that still exists was trimmed. The r53 Ginkgo specs of the dropped `cpu-parent-server` tier are replaced by `m66-pod-resource-update` (12 specs) and the 39 `server-lifecycle` specs.
- Uncovered tests: on freebsd with the gate's tags, 220 test functions; 63 are in no tier. Most are upstream suites never in r53 (TestLibConfig x9, TestRegistrar, ...) and the builder runs some port tests itself (TestPersistCPUSet*, TestJailCPUSetRejectsInvalidIdentity, TestResourceUpdate*, internal/lib TestResourceUpdateSpec*). Port-added FreeBSD tests that no tier and no builder step runs: Test5BSDRSSFeatureGate, Test5BSDRSSRuntimeExecutable, TestFreeBSDPortForward, TestFreeBSDPortForwardHelper, TestFreeBSDPortForwardHostNetwork, TestFreeBSDConfiguredAppArmorProfile, TestFreeBSDDefaultAppArmorProfile, TestFreeBSDConfiguredSeccompProfile, TestFreeBSDRuntimeHandlerSeccompProfile, TestCRIResidentMemoryFields, TestImageLayerAliasCannotBeDeleted, TestBSDArchiveSpecialModes, TestDefaultOperatingSystemPreference, TestExplicitOperatingSystemNeverFallsBack, TestNativeVariantsPrecedeLinuxFallback, TestPodNetworkPortMappings, TestGetContainerInfo*/TestGetInfo. Same gap in r53 (none of them were in an r53 tier), so not a regression.
- `internal/runtimehandlerhooks` and `utils` do not build on freebsd (upstream Linux-only); expected.

## (5) Database r2
- local.sqlite sha256 ee806475... equals result.json database_sha256 and the pin; no -wal/-shm; directory holds only local.sqlite. Receipt PASS, `limitations` present (manifest-registered, nothing installed/no script run, other records from the snapshot), source receipt and database hashes recorded, 11 pkg commands all exit 0 including `check -d -n`.
- The three package sha256 in the receipt equal the files under /usr/obj/5BSD-k8sbase-run16b-{conmon,ocijail,cni}/workdirs/.../work/pkg (conmon-2.2.1_16 3e1b9f60..., ocijail-0.6.1.20261016_26 c1d49381..., containernetworking-plugins-0.6_73 3e577a4a...), each run16b result.json PASS. Registered versions queried from the sqlite file: 2.2.1_16, 0.6.1.20261016_26, 0.6_73; origins match.
- RUN_DEPENDS in the Makefile: conmon>=2.2.1_11, ocijail>=0.6.1.20261016_4, containernetworking-plugins>=0.6_21, container-libs-common>=0 (sysutils/containers-common). The first three are satisfied. The fourth is satisfied by the snapshot's own record container-libs-common 0.67.2_1 (name matches PKGNAME from `make -V PKGNAME`).
- I reproduced the builder's mechanism read-only on a copy of the database with the builder's env (PKG_DBDIR, INSTALL_AS_USER): `pkg-static info -Eg "<pattern>"` plus the `query` of actual-package-depends.sh resolves all four to the expected name/origin/version. package_runtime_dependencies.check_runtime_dependencies fed those four manifest entries returns four checks and passes (real `pkg-static version -t`).
- The database also carries stale records from the snapshot (cri-o 1.37.0.g20260806_16 with old dep lines, kubelet, kubeadm, kube-proxy, kubectl, cri-tools, glib/python312 for conmon). Harmless for `pkg create` of the new package; the receipt says so.

## (6) ab7713832d3 (database tool)
- Fixes the three round-4 lows: symlinks refused before anything is copied (and copytree symlinks=True), each package read once (hash and manifest from the same bytes via tar on stdin), `limitations` list in the receipt. Reviewed by reading plus running: the 9 tests (3 dependency gate, 6 tool) pass.
- Mutation run on copies (scratch dir, original untouched): removing the symlink refusal, the non-PASS parent check, the name/origin check, the receipt `limitations`, the hash check (single read), or the `check -d` step each fails at least one test. Two mutants survive: (a) re-reading the package from its path instead of the held bytes (the "read once" claim is not pinned by any test; the success test passes because the file does not change); (b) dropping `symlinks=True` from copytree (redundant while the refusal is in place). Low. A test that swaps the file between hash and manifest read, or a mock of read_manifest asserting it gets the hashed bytes, would pin (a).
- The limitations assertion only checks the substring "not a guest-built". Low. The source database is hashed against the receipt and then copied; the copy is not re-hashed against the checked value (the resulting receipt records the source hash again, but a swap in between is not detected). Low, writer must already have /usr/obj access.
- Trailers: both new commits (ce2e4cc103c, ab7713832d3) end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` only; no Claude-Session line. Author is the owner.

## (7) Risks for the real build and what to check afterwards
- Does the manifest get all four deps? The mechanism says yes (item 5): with NO_DEPENDS the framework's `actual-package-depends` asks the private database (`PKG_DBDIR=work/package-db`, the verified copy) for each RUN_DEPENDS pattern, and the builder then (a) recomputes the declared list with `-V RUN_DEPENDS`, (b) requires `len(checks)==4` and each name/origin/version to satisfy the constraint, (c) fails if `package.log` contains "not registered". The build fails closed on any miss. After the build check in work/result.json and manifest.json: result PASS; `runtime_dependencies` has exactly conmon 2.2.1_16, ocijail 0.6.1.20261016_26, containernetworking-plugins 0.6_73, container-libs-common 0.67.2_1 (origins sysutils/conmon, sysutils/ocijail, net/containernetworking-plugins, sysutils/containers-common); package.log has no "not registered"; the package holds two files and +MANIFEST names version 1.37.0.g20260806_66; stage_binary_sha256 equals the hash of /usr/local/bin/crio inside the .pkg; `full_source_tiers` has 55 entries; `candidate_record_sha256` equals c7c1189e...; result.json `port_inputs` equals the record's. The dependency pins are minimum versions, and the check says nothing about whether those payloads work; scope stays metadata only.
- Fresh-work-dir drift: the builder re-runs verify_source before stage, check-plist and package and again after. If `stage` writes anything into the source tree (the replay never built), the run fails there, loudly, after the long tiers; it is not a pass-with-drift. The previous builds with this builder worked on other trees, so I expect no drift, but it is the likeliest place for a spurious stop.
- Everything in the record is pinned to file content, not commits: any later edit under sysutils/cri-o, Mk/ or Templates/ (including a rebase of the branch that touches them) invalidates the record and the builder refuses. Do not rebase or merge between now and the build; the port tree must stay at ce2e4cc103c content.
- Cost: the 55 tiers ran about 7 minutes on a warm Go cache here; a cold cache in the real work dir is longer (nice 20, all CPUs, under run-heavy-build as the README requires).

## Findings, ranked
1. (low, owner decision) _66 does not contain the r53 features: host-network sampler, tx-drop decoding, network-stat bounds, stats cache, container-jail metrics, CNI generation intent/fexec (16 r53 patch files are absent from files/; their tiers are dropped, rightly). The record is honest about this (tier_changes), and the handoff calls r53 a separate candidate, but nothing in the record says "r53 network-stats work is not in _66". If the guest plan still needs those, the build is a different feature set than the r53 review. Confirm intent.
2. (low) TestPortsSampleConfig validates the packaged etc/crio/crio.conf.sample, but neither a tier nor the builder runs it (the builder never runs `make test`). I ran it: PASS. The record's note "the port do-test covers it" is only true if someone runs `make test`. Either run it once after the build against the staged sample, or add a post-stage step later.
3. (low) Port-added FreeBSD tests with no gate (list in item 4: RSS, port-forward, AppArmor/seccomp profile, resident memory fields, alias delete, archive modes, platform OS, port mappings, inspect). Pre-existing in r53. Consider one extra tier set later; not needed for this build.
4. (low) The two surviving database-tool mutants and weak limitations assertion (item 6); copy-after-check not re-hashed.
5. (low) The self-symlink skip in the gate is tied to the directory name and its resolved target (item on source_files); documents itself only in code.
6. (low) README.crio-linux-handler:25-32 still describes the r53 record (110 inputs, 10,022 entries, five tiers, 33 specs). Stale text, not part of any check.
7. (info) Record status says not compiled/not run. I ran all 55 tiers on a copy; the result (all pass) is evidence for the tiers only, not for the package, which is not built.

Open: nothing blocks the build. The package, its runtime behaviour and the guest remain unqualified.

## Round 6: schema-2 preparer import

Commit bea71d72a31 (parent ab7713832d3) on k8s/worker-builders. Read-only
review; mutations ran on copies under /usr/obj/review-r6-scratch.

Verdict: READY. No blocking or medium finding.

Verified
- cmp identity: prepare-worker-package-set.py and test-worker-package-set.py
  at bea71d72a31 are byte-identical to the uncommitted files in
  /usr/obj/5BSD-ports-k8s-integration-r2/Tools/5bsd-cloud. The commit touches
  only those two files (45 insertions, 9 deletions).
- Helper interface: the preparer imports verify_port_package_build from the
  branch's worker_package_build_provenance.py; the call
  (item with archive/sha256/build_report, port path) matches the helper's
  signature and return dict. The only difference between the branch helper and
  r2's copy is the nested files/ handling (5b24ec68ff4); the preparer needs
  nothing else from r2. Not importing the r2 helper was correct (it would
  reintroduce "nested directories ... unsupported").
- Schema-2 against consumers: the preparer writes result, scope text,
  payload_sha256, packages, package_provenance_schema 2, package_provenance
  (name/version/origin/sha256/source/binding), build_provenance,
  worker_build_provenance_checker_sha256 (hash of the file it also copies into
  the output), provenance_checker_sha256 (crio helper copy), and ports_root
  (resolved, under /usr/obj). verified_worker_packages() reads exactly these
  and re-runs verify_port_package_build (and verify_crio_build for cri-o) on
  the receipt. cri-o evidence carries port_inputs_sha256, build_report_sha256
  and package_sha256, which the consumer compares. Builders on the branch
  (kubelet, kubeadm, kube-proxy, ocijail, conmon, cni, cri-tools) write the
  report keys the helper reads (result PASS or the cri-tools pending value,
  package_path/package_sha256 or package{path,sha256}, port_inputs,
  builder_sha256, retained builder.py).
- Fail-closed: missing or wrong build report, report that is a symlink or
  outside /usr/obj, non-passing result, port-input drift (wrong ports
  revision), archive/report digest mismatch, symlinked archive, missing or
  drifted retained builder, changed frozen inputs, symlinks and specials in
  port inputs all raise in the helper. A required package absent from the
  selection raises before any output exists; wrong origin, hash mismatch,
  ABI, dependency and conflict failures raise before output. No home paths, no
  root requirement, no network (make -V only, tar -xO, local copies); work dir
  must be new and under /usr/obj.
- Tests: 9/9 pass. Suites test-worker-packages, -package-freshness,
  -base-repository, test-crio-build-provenance and test-worker-provenance
  pass on the commit tree.
- Commit message: accurate (verified the nine-case and suite claims; the
  "all eight, cri-o keeps verify_crio_build" description matches the code).
  Trailer is Co-Authored-By: Claude Sonnet 5.5 only; no Claude-Session line.

Mutations (preparer copy, test-worker-package-set.py)
- skip verify_port_package_build (empty record): caught (assembly case).
- skip verify_crio_build: caught (both required-build-report and assembly).
- schema 2 -> 1: caught. Binding never CURRENT_PORT_BUILD_VERIFIED: caught.
- archive hash check removed: caught ("hash").
- required-package-missing check changed to continue: SURVIVES.
- ports-under-/usr/obj check removed: SURVIVES.
- required-origin check removed: SURVIVES.

Findings, ranked
1. Low, test gap: no preparer-level case for a selection that lacks a required
   package (mutation survives; the consumer's REQUIRED_PACKAGES coverage check
   would still reject the output, so it is defence in depth, not a hole). The
   existing required-build-report case fails at cri-o first and never reaches
   the other seven. Same for the ports-root and required-origin checks.
2. Low, late failure: a cri-o archive sourced from /var/cache/pkg passes the
   preparer (selection allows the cache, verify_crio_build does not require
   /usr/obj for the archive) and is refused only by
   verified_worker_packages ("current build provenance cannot reference a
   package cache"). Other required packages fail early because the helper
   demands package_path under /usr/obj. Read from code, not run.
3. Low, operational: the preparer default --ports is
   /usr/obj/5BSD-ports-kubernetes while the project instruction names
   /usr/obj/5BSD-ports; callers must pass --ports explicitly. Reports that
   list frozen_inputs (cri-tools, kube-proxy) are re-hashed at build-worker
   time, so a /usr/src or go change after the build invalidates a prepared set.
4. Info: build-worker imports the helper from its own directory; the receipt's
   helper copy is hash-checked only against the receipt value the preparer
   computed from the same file, so it does not bind to the consumer's copy
   (build-worker records BUILDER_INPUTS hashes in inputs.json). Pre-existing.

Downstream chain after prepare passes (build-worker.py main flow)
No schema or field mismatch found that would stop build-worker.py.
- worker_packages.verified_worker_packages: matches the schema-2 output (above).
- worker_base_repository.verify_base_repository: schema, record, abi,
  generation, repository_root, catalog_files (meta, meta.conf, packagesite.pkg,
  data.pkg), source_identity and package_set_identity are emitted by
  /usr/src/usr.sbin/bsd-build/package-repository-provenance.py; the current
  latest-built generation (16.snap20261207112828) has those four catalog files
  and a system-packages-provenance.json. Requirements that remain
  inputs, not mismatches: the receipt must name the current latest-built
  generation (republishing makes older receipts stale), and
  --source-provenance must be the same source-state receipt the repository was
  built from.
- worker_provenance (schema org.5bsd.build-source-provenance.v1, record
  source-state) matches source-provenance.py. worker_rootfs only handles the
  rescue links and the root-copy receipt.
- BUILDER_INPUTS names files that all exist on the branch.
- Not exercised: a full build-worker run (needs a staged root, VM tooling and
  makefs); the downstream chain was checked by reading both sides.

## Round 7: kube-proxy builder retention

Commit 199a95ad76b (parent bea71d72a31), Tools/5bsd-cloud/build-kube-proxy-package.py and its test. Reviewer: independent, read-only; mutations ran on copies in /usr/obj/k8s-r7-mut.

Verdict: **READY**

Checked:
- Placement: `shutil.copyfile(__file__, work/'builder.py')` is the line right after `os.umask(0o077); work.mkdir()` and before the report dict, `save()` and any build step. Nothing can write a report without the copy attempted first. An exception from the copy propagates out of build_current before any result.json exists (fails closed). It is the same call as the older-revision path (line ~337): copyfile follows a symlinked `__file__` source, creates a new regular file under the 0o077 umask (mode 0600; run 22's file is -rw-------), and cannot overwrite because `work` must be fresh (`work.exists()` is refused earlier).
- Same bytes: the report hash is `sha(Path(__file__))`, taken after the copy, so it is a second read of the builder, not the copied bytes. This is the same as the older path. A builder edited between the two reads makes the verifier fail on a hash mismatch (fail closed), so it is not a hole. Hashing the retained copy would remove the window. (Low, optional.)
- Run 22 (/usr/obj/5BSD-k8sbase-run22-kubeproxy): builder.py is a regular file, 27636 bytes. Its sha256 is c5af72af...001e, equal to result.json builder_sha256. It also equals the sha256 of `build-kube-proxy-package.py` at 199a95ad76b (git show).
- Tests: in place, 20/20 OK. Mutations on a copy: removing the copy fails `test_current_build_retains_builder_matching_report` (is_file assertion); writing 'wrong' bytes fails it (hash comparison); the original passes. Copying the suite outside the ports tree makes two older tests (patch-file path tests) error on their relative path. That is a location artefact, not related to the commit.
- Package inputs and contents: the diff touches only the builder and its test, and the PORTREVISION and `inputs(port)` (port tree files) are unchanged (portrevision 16 in runs 21 and 22). The binary_sha256 is 92b0a4be96e5...3002e in both run 21 and run 22. Only builder_sha256 differs between them (f2efb069... in run 21, c5af72af... in run 22), as expected from a changed builder.
- Commit message: accurate; the only trailer is `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`; no Claude-Session line.

Ranked findings (none blocking):
1. Low: the retained copy and the report hash are two separate reads of the builder (see above). Same as the older path. Verifier fails closed on a mismatch.
2. Low: the test silently skips when /usr/obj is not writable, so it would not run in a read-only checkout. It also mocks `sha` and the Go environment, so it proves retention and hash agreement, not the full build. The verifier is not called on a real report in the test. Run 22 is the end-to-end evidence for that.
3. Info: run 22's builder.py equals the committed builder; I did not run prepare-worker-package-set.py (read-only review).
