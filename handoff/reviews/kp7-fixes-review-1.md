# Review 1: KP7, ports branch k8s/kp7-fixes (6972d210b25..60936be3d68)

Reviewer: independent, read-only, 2026-12-24.

Scope: the nine commits in `/usr/obj/5BSD-ports-kp7`:

- `8d8aaa7fbf5`: cri-o builder file-scoped gate.
- `e332394af10`: native control-plane builders.
- `f20eb4810bc`: CNI/racctd READMEs.
- `3b053e17b4b`: exact kubelet certificate subject.
- `ee61a1bcbb8`: CRI lab storage reserve and SSH key.
- `daa38ded3e1`: offline API certificate check, node-ip, .2 reserved.
- `77a0a0c2d01`: CRI-O deployer digests and `ocijail_deploy_provenance`.
- `b1163138614`: virtio-rng.
- `60936be3d68`: README.udp-services.

I checked them against the triage table
`k8s-integration-worktrees-triage-2026-12-23.md`, and spot-checked the KP7 verdicts written into
`/home/koryheard/5bsd-issues`.

What I did:

- Read every diff and the code it calls: `crio_build_provenance.py`, `worker_package_build_provenance.py`,
  `build-ocijail-package.py` at both bases, and `native_control_*`.
- Compared the imported files with the r2 worktree copies (`cmp`).
- Ran `git merge-tree --write-tree ad9bae8824b 60936be3d68`, which is read-only.

Nothing was built, run or tested, and no test was executed. File:line references are to the branch tip.

## Verdict: READY WITH CONDITIONS

There is no High finding. The security-relevant changes are correct:

- the exact subject match;
- the digest validation and shell quoting before the root guest script;
- the offline API certificate check;
- the fail-on-missing file-scoped gate.

Two Mediums tie committed code and tests to the retiring `k8s-integration-r2` worktree. Because of them, part of the
import does not run from the maintained tree, and one test does not test the branch at all. Fix both before merging.
The fix check can be by diff only. The branch must also be rebased (see the rebase section), and the CRI-O r71
candidate record must be made with the rebased builder.

## What is right

1. **8d8aaa7fbf5, the file-scoped gate** (`build-crio-package.py:90-133, 217-242`).
   - The five steps are one table, with the same file lists, env (`CGO_ENABLED=1` only for the cpuset step), logs and
     report keys as before.
   - `module_root()` now runs on every build, not only with a candidate. It runs before the record tiers.
   - Every file must be a regular non-symlink file, otherwise `ValueError` names the step and the file.
   - The `cwd` is the module root in every step, which is what each old `parent.parent(.parent)` evaluated to.
   - The AST test refuses any two-argument `next()`, so the old skip pattern cannot return unnoticed. The
     each-missing-file case is red on the old builder (the symbols do not exist there).
2. **3b053e17b4b, the exact subject** (`kubelet_client_rotation_evidence.py:15-30, 151, 193-195, 212`).
   - The node name must be a DNS subdomain, which rules out `,`, `+`, `\` and `=` in the expected CN.
   - The subject is split on `,` and must be exactly the set {CN, O} with two fields.
   - Escaped commas, multi-valued RDNs, duplicated attributes and extra RDNs therefore all fail.
   - The CSR output must start with `subject=`.
   - The new tests use real openssl and are red on the old code: the substring check accepts `worker-a-evil`, so no
     exception is raised. The leaf case reaches the leaf check before the CSR check (line 151 comes before 195), so it
     tests what it names.
3. **77a0a0c2d01, digests and quoting** (`deploy-crio-package-lab.py:26-30, 93-102`; `ocijail_deploy_provenance.py:21-24`).
   - `require_digest` is `[0-9a-f]{64}` with `fullmatch`, so a trailing newline is refused.
   - It runs before `verify_crio_build` and before any guest contact.
   - Every substituted digest is also `shlex.quote`d.
   - `verify_runtime` is stricter than the inline code it replaces:
     - the report must not be a symlink and must be under /usr/obj;
     - every required step must be PASS;
     - `package_payload_matches_stage` must be true;
     - the builder hash, the gate test inputs and the logs must match the maintained tree;
     - the retained source and header pins are checked;
     - the current port inputs are checked through `verify_port_package_build`;
     - the payload hash is checked;
     - name, origin, version and ABI must equal CRI-O's dependency.

   I checked the report keys it reads against `build-ocijail-package.py` at both 6972d210b25 and ad9bae8824b: all are
   written (`package_path`, `stage_binary_sha256`, `header_inputs`, `user_gate_process_sha256`, `user_gate_inputs`,
   `builder_sha256`, `port_inputs`), and both builders require the same "PASS 63" marker. The new `require_digest` on
   `stage_binary_sha256` correctly forced the `'fixture'` value out of test-crio-deploy-qualification.
4. **daa38ded3e1, the offline API certificate check** (`prepare-native-worker-bootstrap.py:18-33, 67`).
   - It verifies the receipt-checked bytes through temporary copies, not the paths.
   - Both certificates must have more than 300 s left (`-checkend`), and the leaf must verify as `sslserver` for the
     endpoint IP against the cluster CA.
   - The commit states correctly that this is a preflight, not proof of a live server.
   - `kubeletExtraArgs` as a name/value list is the right form for `kubeadm.k8s.io/v1beta4` (line 96).
   - Refusing .2 in `native-worker-address.py` matches the Linux preparer's default of .2 (line 146).
5. **ee61a1bcbb8, the storage reserve** (`check-cri-sandbox-lab.py:41-42, 237, 251, 262, 432-437`).
   - The default reserve is unchanged.
   - An explicit reserve needs a budget and must lie in 256 MiB..32 GiB, and it is recorded in the report.
   - Staging requires `avail - size >= max(256 MiB, size)`, as the commit says.
   - The reserve is an integer from argparse, so the shell text it is pasted into stays safe.
6. **e332394af10, the native builders.**
   - The files are byte for byte the r2 copies (checked with `cmp` for `bootstrap-native-control-image.py`; the commit
     states one test adaptation).
   - The package builder pins the Go toolchain files, the builder hash and the port inputs, and re-checks them around
     every make target (`guard()`, `build-native-control-package.py:139-141`).
   - It checks the manifest identity, ABI and prefix, and the staged-versus-packaged binaries.
   - `native_control_package_set.verify_set` binds the report to the selection digest, the build evidence, the payload
     directory and an exact tar member set with per-member hashes (`:111-125`).
7. **The triage table matches the commits** (contents, origins, adaptations). The READMEs (f20eb4810bc, 60936be3d68)
   are dated notes and claim nothing they do not show.

## Medium

### M1. `test-ocijail-deploy-provenance.py` tests the r2 checkout, not this branch

- `Tools/5bsd-cloud/test-ocijail-deploy-provenance.py:4` does
  `sys.path.insert(0,'/usr/obj/5BSD-ports-k8s-integration-r2/Tools/5bsd-cloud')`. `import ocijail_deploy_provenance`
  therefore loads r2's copy, and through it r2's `worker_package_build_provenance.py`. That file **differs** from this
  tree's.
- The `Evidence`/`SourceEvidence` classes (`:58-63, 85-90`) copy r2's `build-ocijail-package.py`, which also differs
  from this tree's, plus r2 port files. They check them against the retained `/usr/obj/5BSD-ocijail-r15-package-20261204-r1`
  report.

So the commit's "All three tests pass" is evidence about the r2 module (byte-identical today for
`ocijail_deploy_provenance.py` only), not about this tree. The test will error once r2 is retired, which the triage
proposes. A future edit to the branch's module is never tested.

`test_native_control_package_set.py:17-18` has the same r2 port root. That case skips when the receipt is absent, so
it does no harm, but it is also not about this tree.

**Fix:**

- Import from `Path(__file__).parent`, as the other tests do.
- Build the Evidence fixtures from this tree's `build-ocijail-package.py` and gate files, plus a synthetic report and
  logs written by the test. Use the r15 receipt only as an optional skip-if-absent case, as e332394af10 did for its
  receipt.
- Point `test_native_control_package_set` at `HERE.parents[1]`.

### M2. `bootstrap-native-control-image.py` trusts only the r2 worktree, so it cannot run from the maintained tree

`bootstrap-native-control-image.py:38-40`:

```
canonical = Path('/usr/obj/5BSD-ports-k8s-integration-r2/Tools/5bsd-cloud')
if Path(__file__).resolve() != canonical / 'bootstrap-native-control-image.py':
    raise SystemExit('invoke canonical bootstrap, not a local copy')
```

Run from `/usr/obj/5BSD-ports` or any branch worktree, the bootstrap refuses to start. Its trust root, the copy that
the local `/mnt/workdisk` modules must equal (`check_modules`), is an uncommitted, to-be-retired checkout.

Today its `worker_*` modules already differ from this tree's, so even run from r2, the local copies would be compared
against stale modules. The direct `/usr/obj` mode of `build-native-control-image.py` does not need the bootstrap, so
only `--local-workdisk` is affected. But the commit and the triage say the import "completes" the native image line,
and AGENTS.md forbids reusing old checkout paths for new builds.

**Fix:**

- Derive `canonical` from `Path(__file__).resolve().parent`, after checking that it is under `/usr/obj` and not a
  symlink. Or take it from a required argument that is checked against a git-tracked tree.
- Update `test_native_control_bootstrap.py` so a copy outside that root is still refused.
- If the workdisk mode is not wanted, delete the bootstrap and say so.

## Low

- **L1. The certificate metadata checks are still membership checks.**
  - `kubelet_client_rotation_evidence.py:50` (`_cert`) and `:229` (CSR metadata) accept extra organisations, for example
    `["system:nodes","system:masters"]`, in the API metadata.
  - For v2 evidence the cryptographic checks (`:151`, `:195`) reject this, so the exposure is v1 metadata-only evidence.
  - The commit says "must now be exactly"; that is true of the cryptographic subjects only.
  - Fix: require `subject_orgs == ["system:nodes"]`, or reword the commit and the README.
- **L2. `ocijail_deploy_provenance.REQUIRED` and the log markers duplicate the builder's step list and will drift.**
  - At `:9-19`: r31's builder adds `rss-path-removed` (ad9bae8824b `build-ocijail-package.py:220`), and `REQUIRED` does
    not list it.
  - The deployer therefore does not itself require it. `result == 'PASS'` covers it only if the builder never records a
    PASS result with a failed step.
  - "PASS 63" and "Ran 12 tests" are copied from the builder.
  - Fix: export the step list and markers from `build-ocijail-package.py`, or check every `run()` key the report records.
- **L3. The file-scoped gate test does not prove the wiring.** `test-crio-file-scoped-steps.py` tests the table, the
  helpers and the absence of `next(..., None)`. It does not test that `main()` calls `file_scoped_steps()` before
  `qualify()`; removing line 220 would pass. Optional: an AST check that `main` calls it. Pre-existing and not KP7's:
  the persistence step still compiles only `resource_config_freebsd(_test).go`, so the separate
  `resource_config_resource_fields_freebsd_test.go` is not run by it.
- **L4. Operator inputs are pasted into shell text.**
  - `check-cri-sandbox-lab.py`: `--ssh-key` is not checked (existence, symlink).
  - `deploy-crio-package-lab.py:45`: `remote_dir='/tmp/'+w.name` is pasted unquoted into the root script (pre-existing;
    `w` is operator-chosen). Quote it, or restrict `w.name` to `[A-Za-z0-9._-]+`.
- **L5. The issue verdict for `2026-12-04-ocijail-rss-rule-name-reuse-race.md` is stale after the rebase.**
  - It says "OCIjail still accepts the annotation and still installs/removes the rule".
  - That is true at 6972d210b25, but ocijail r31 (9d0121428cc, ad9bae8824b) refuses the annotation at create, stops
    advertising it, and pins this with `tests/rss-path-removed.sh`.
  - Update the verdict when rebasing: the residual is only `delete.cpp`'s by-name removal of a pre-E5-3 container's
    recorded rule.
  - The other spot-checked verdicts (file-scoped steps, mount inventory, PID limits, CSI unpublish, pf dual-stack)
    cite the right commits and claim no run they did not make.
- **L6. `check_api_certificates` discards the openssl stderr.** At `prepare-native-worker-bootstrap.py:27-33`
  (`capture_output=True, check=True`), so a refused certificate surfaces as a bare `CalledProcessError`. Raise a
  `ValueError` that carries stderr.
- **L7. `b1163138614` is py_compile only.** `virtio_random_load="YES"` is harmless if GENERIC already has
  `device virtio_random`, but the change has no boot evidence. It is lab-only and stated as such.

## Rebase onto k8s/e5-3-memory ad9bae8824b

- `git merge-tree --write-tree ad9bae8824b 60936be3d68` gives a clean tree (5d003c39558). No file is touched by both
  6972d210b25..ad9bae8824b and 6972d210b25..60936be3d68, so the rebase is textually clean.
- **Builder hash.** ad9bae8824b does not change `build-crio-package.py`, so after the rebase CRI-O r71 is built by
  8d8aaa7fbf5's builder.
  - `crio_build_provenance.verify_full_qualification` (`:32-37`) and the builder (`:166-170, 200, 212, 268`) require the
    candidate record's `qualification_helpers['build-crio-package.py']` to equal the running builder's hash.
  - Any r71 candidate record made with the pre-rebase builder is therefore refused. Make the r71 record after the
    rebase. Its `port_inputs` change with r71 anyway.
- After the rebase, rerun the host unit tests touched here on the rebased tree, M1's included once it is fixed. These
  are test-crio-file-scoped-steps, test-crio-deploy-qualification, test-crio-package-provenance,
  test-ocijail-deploy-provenance and the native control tests. The deployer's `verify_runtime` must then accept an
  r31 report.

## Conditions to reach READY

1. Fix M1 and M2 (fix check by diff).
2. Rebase onto ad9bae8824b, update the L5 verdict, and rerun the host tests on the rebased tree.
3. Build the CRI-O r71 candidate record with the rebased builder.
4. L1-L4 and L6 may go with the fix round or be recorded.

---

## Re-check 1 (2026-12-24): k8s/kp7-fixes e5b52dd775b

Reviewer: same, read-only. I read the three fix commits and checked the rebase base. Nothing was built or run, and I
did not run the host tests myself. Worktree `/usr/obj/5BSD-ports-kp7` was clean.

### Verdict: READY (code review)

Both Mediums are fixed, the branch is rebased and L5's verdict is updated. One condition is not shown by this
re-check: the host tests. Only the commit messages report them passing.

| Condition | Result |
|---|---|
| M1: r2 paths in the tests | **Fixed** (a2ed6e67e50). `test-ocijail-deploy-provenance.py` imports from its own directory (`HERE`). `Evidence` copies this tree's `build-ocijail-package.py` and gate files and writes a synthetic report and marker logs. `SourceEvidence` builds a synthetic retained work tree. No case reads `/usr/obj/5BSD-ports-k8s-integration-r2` or the r15 receipt any more. `test_native_control_package_set.py` uses this ports tree; the real-receipt case now skips with "made for another ports tree", and the two synthetic cases carry the logic. |
| M2: bootstrap trust root | **Fixed** (396dc5b1dfd). `canonical_root()` uses the bootstrap's own directory and refuses three cases: a path through a symlink, a directory outside `/usr/obj`, and a bootstrap or vouched module that is untracked (`ls-files --error-unmatch`) or differs from HEAD (`diff --quiet HEAD`, which covers staged and unstaged changes). The five new cases use a temporary git tree and error on the previous bootstrap. |
| Rebase | **Done.** The branch sits on k8s/e5-3-memory **4f008a4f113**, the current tip, which is newer than ad9bae8824b (both are ancestors). Every commit was re-hashed (23a880cbc8a...cf21066ad2e), plus the three fix commits. |
| L5 issue verdict | **Updated.** `2026-12-04-ocijail-rss-rule-name-reuse-race.md:3` and "Update 2026-12-24": fixed on the k8s line at ocijail r31. The residual is only the by-name delete of a container created before r31. The claims are qualified: not merged, no package built, no guest run. |
| L2 (partial) | e5b52dd775b adds `rss-path-removed` to `REQUIRED` and its marker to `GATE_MARKERS`, with two red-able cases. The lists are still copied from the builder, which is recorded in the commit. No real r31 build report exists, so acceptance of one is not shown. |
| Host tests | **Not verified here.** The commits report 24, then 26, passes of test-ocijail-deploy-provenance, plus the bootstrap cases. No log in the tree shows the full set listed in "Rebase" above running on the rebased tree, in particular test-crio-file-scoped-steps, test-crio-deploy-qualification and test-crio-package-provenance. Attach the command output to the handoff before merge. |

### New Low

- **R1-L1.** The trust root of `canonical_root()` is "committed in whatever ports work tree under `/usr/obj` the
  bootstrap is run from". That can be any branch, including an unreviewed one. This is acceptable for a lab tool,
  but say it in the docstring: "committed" is not "reviewed".

### Still owed

- The CRI-O r71 candidate record must be made with the rebased builder (8d8aaa7fbf5's hash), after the E5-3
  round-2 content is final. See e5-3-review-2.md, "PORTREVISION".
- L1, L3, L4, L6 and L7 stay as recorded lows.

Historical README paths that name r2 (`README.worker-stage-transfer:62`, `README.cpu-topology:14,55`) pre-date this
branch. They are records, not new uses.
