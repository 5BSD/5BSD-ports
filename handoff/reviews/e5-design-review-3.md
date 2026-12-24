# Review 3 of kubernetes-e5-runtime-enforcement.md (rev 3)

Reviewer: independent, read-only. Date 2026-12-13. Rounds 1 and 2: `e5-design-review-1.md`,
`e5-design-review-2.md`. Checked against the CRI-O checkout
`/usr/obj/5BSD-kubernetes-upstream/cri-o` (`internal/oci/runtime_oci.go`,
`internal/oci/container.go`), the ocijail port patches, `dev:sys/sys/rdom.h`,
`dev:sys/kern/kern_rdom.c`. Unverified by me: r66 CRI-O, the kubelet fork, conmon.

## Round-2 findings: status

Resolved and verified against sources:
- N2: the trigger now matches CRI-O's order. `UpdateContainerStatus`
  (`runtime_oci.go:1166-1264`) runs `state`, waits for the exit file, runs `state` again, reads
  the exit file, then stats `<bundle>/oom`; a writer inside `ocijail state` on its first stopped
  report therefore exists before the test. The early-return branch (first `state` fails) is
  handled honestly (plain exit, never a guessed OOM). `ocijail` records `bundle` in its state
  (`patch-zzz-create-channel`: `state["bundle"] = bundle_path_`), so `state` can find the path.
- N3: re-derived. E5-1's rdom calls are `RDOM_OPEN` (depth 3), `RDOM_POLICY` on the container
  domain (`rdom_cpu_claim`: no limited ancestor or descendant; the pod domain is unlimited),
  `jail_set rdom_fd`. None involves nesting; a pod quota above a container quota is `EBUSY` on dev
  (`rdom_cpu_claim` checks ancestors and `cpu_below`), which is exactly why E2N gates E5-2. Fixed.
- N4: the per-resource table (redundant, mixed, none declared -> 0; pod-level resources and
  overhead rejected) is correct against Linux's declared-all rule, covers memory, and K12/C25
  exist. See M5 for one inconsistency.
- N6: boot check plus runtime check, no build-time kernel claim, `kern.rdom.features` confirmed
  to be a read-only sysctl constant (`kern_rdom.c:269-271`), and the worker image / build-bsd
  question is left explicitly open for E5-0. Acceptable under AGENTS.md (only performed checks
  are reported).
- N7: G-K8 covers BestEffort, Burstable (request only, request+limit), Guaranteed, init
  containers, with assertions a-c; the Event is deduplicated per pod UID.
- N8, N9 (partly), N10-N13: addressed (see M6 for N9).
- N1: the delta/baseline/stop-suppression rule is the right shape, but see M1, M2, M3.

## Medium

### M1. Sweep rule contradicts itself and strands a crashed create (3.4)

The pod rule requires (b) "the infra container has **no state file and no intent record**". The
container rule, in the same paragraph, retires a domain with "no state file for it ... (an intent
record without a jail is such a case)", i.e. it counts an intent record as no state. The intent
record is a state file (3.4 step 3), so the two rules disagree on the one case the intent record
exists for. Read literally, the pod rule never retires the pod domain of a CRI-O or ocijail
crash during `RunPodSandbox`: the intent state file stays, so (b) fails forever and the domain
(and its uid slot) leaks, because nobody calls `ocijail delete` for a sandbox CRI-O does not
know. Fix: define the orphan as "not in the keep list AND the create lock is free (not held
by a live ocijail) AND (no state file OR state phase is `intent`/jail-less) AND members==0 &&
prisons==0"; the sweep then deletes the state and retires the domain. State explicitly that the
create holds the per-container lock (a `flock` released by the kernel on crash) from the intent
write until the jail exists; today only the short `state_init_lock` around directory creation
exists (`patch-zz-lifecycle`), so this is new and must be listed in E5-0. The minimum-age
condition (d) is described as "60 s" but implemented as "id below the highest id seen at the
previous sweep": there is no clock; pick one and say that a first sweep after a CRI-O restart
skips everything once.

### M2. `mem_oomerr` must be counted on the faulting process's own domain, not walked up the chain (3.5, 4.3, 10.4)

The delivery of BUS_OOMERR is attributed to a process, hence to one domain (the container's);
that already covers a refusal by any ancestor. Walking the chain for `mem_oomerr` only re-imports
the sibling attribution (class (ii)) that the counter exists to remove: a sibling's SIGBUS raises
the pod domain's count. Rule: `delta(mem_oomerr, container domain) > 0`; chain walk only for the
interim `mem_failcnt` rule, which has no such counter. Also record for E4a that
`rdom_state` has exactly one spare word (`reserved[1]` after `members`, `rdom.h`), so the counter
consumes the last spare of that structure.

### M3. Stop-in-progress: accessor missing, flag volatile, a better source exists (3.5)

Verified in the checkout: `stopping` is set only by `SetAsStopping()` (called only from
`StopContainer`, `runtime_oci.go:953`), never reset, has no public accessor, and is in memory only.
The design's list "StopContainer/StopPodSandbox/RemoveContainer" is accurate only in that the
latter two reach `StopContainer`. Consequences: (1) a one-line accessor patch is needed (list
it); (2) after a CRI-O restart a container whose stop was requested earlier looks unstopped and,
with a positive delta, is reported OOMKilled when the status is re-read on restore; (3) a
container that dies by itself while `StopContainer` is racing (Living check fails) is
correctly unflagged. Recommend recording the stop request where it survives: ocijail sees
every `kill` CRI-O issues, so `ocijail kill` can set `stop_requested` in the state file and the
final readback (which already runs in `state`) can include it; CRI-O's in-memory flag stays as the
fast path. Without this the "never reported after a stop" claim in 3.5 and decision 10.4 is only
true until the first CRI-O restart.

### M4. Tests contradict the rule or cannot fail (6.1, 6.3, 3.4)

- 6.1 requires "sibling refusal at the pod limit, then an unrelated exit 1 of another container
  in the same pod is **NOT** reported (baseline)". The rule and 3.5 class (ii) say it IS reported
  if the refusal happened during that container's run, and 6.3 step 4 says "judged by the delta".
  Define the two timings as two cases (refusal before this container's start: not reported;
  during its run: reported under option B, not under A) in both places.
- 6.3 step 4 contains "reported only if the pod domain's counter rose ..." as an expectation: a
  conditional expectation cannot fail. Make each variant deterministic with a fault knob or an
  ordering barrier (the hog signals readiness over a pipe/file).
- The 100-cycle test asserts "the number of retired-but-unfreed domains (from the uid-count
  headroom, read as `max_per_uid` minus the sweepable count) equals exactly the number of shapes
  that pin pages". Section 13 admits no sysctl exposes this. Until a GENERIC-TEST knob or an
  existing counter provides it, the assertion is unfalsifiable. Require the knob in E5-0 or drop
  the equality and assert "does not grow with cycles".
- The mutation switch (compile-time define, shipped-binary scan) is good; say the scan runs in the
  port's `do-test`/candidate record so it is part of the gate.

### M5. Slice gating contradicts decision 10.4; overhead text contradicts K2 (3.3, 8, 6.4, 10.4, 13)

Section 8 and 6.4 make `mem_oomerr` an unconditional prerequisite of E5-3; decision 10.4 offers
option (B) "E5-3 ships on `mem_failcnt` deltas"; section 13 says "until E4a delivers it, option (B)
is the only shippable choice". Pick one: make the slice table conditional on the owner's answer
(A: E5-3 waits for E4a+oomerr; B: ships with the documented class and a follow-up slice), and
keep the unit and lab tests for the rule in both forms. Separately, the 3.3 table says overhead
is "rejected at admission ... until E5-2 (CPU) / E5-3 (memory)" but item 5 and K2 say overhead CPU
stays rejected in v1 (E5-2 does not accept it). Also, rejecting overhead MEMORY at admission is
new behaviour: `freeBSDPodCPU` today sums overhead memory into the RSS annotation without
rejecting; state that this is a deliberate tightening and which tests change. "Rejected at
admission" is in fact an error from `applySandboxResources` at sandbox creation (a sync failure),
not an admission handler; reword so the user-visible effect is exact.

## Low

- L1. 3.5: the baseline refresh at `start` must happen before the container process is released
  (before the start token), else a refusal in the first milliseconds is absorbed into the baseline
  for the pod domain. State the ordering; for the container's own domain the baseline stays 0.
- L2. `ocijail exec` processes (probes, `crictl exec`) run in the container domain and contribute
  failcnt/oomerr to the container's delta; say so (probes failing at the limit would count; that
  is arguably right, but name it).
- L3. Section 12 still says "E5-1 now needs E2N" in the rev 2 changelog; mark it superseded so a
  reader of section 12 alone is not misled (13 corrects it).
- L4. `ocijail state` gaining a write side effect (idempotent file writes under its state lock) is
  acceptable, but `state` is also called in hot status paths; say that the stopped-first-time
  check is a single flag read in the common case and that a failed write returns the state normally
  with a logged error (not a `state` failure, which CRI-O treats as "container vanished", exit 255
  path).
- L5. "Rejected at admission" for pod-level `spec.resources` in E5-1: confirm the API server does
  not itself accept the pod-level resources feature gate state on this cluster; otherwise the
  rejection path is exercised often. (Not verified.)
- L6. Section 9's size table is still the rev 2 numbers; the sweep lock work (M1), the `kill` record
  (M3) and K12/C25 add roughly 100-200 lines; adjust or say they are inside the +30%.

## Assessment of the owner decisions as now written

1, 2, 5-9, 11, 12: agree. 3: agree (E5-1 on dev E2). 4: decidable now, but recommend (A) with
the own-domain counter (M2) and require the answer to drive the slice table (M5). 10: agree; E5-0
must settle whether the worker image is a build-bsd target before any claim.

The design is close. The remaining defects are specific and local (sweep contradiction and
crash-orphan, counter scope, stop persistence, three test statements, one gating
inconsistency), none needs new research; but the sweep rule lands in E5-0 and as written leaks
crashed creates, so I cannot call it READY.

VERDICT: NOT READY
