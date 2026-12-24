# Implementer checklist (before asking for review)

Built from findings reviewers raised repeatedly through 2026-12-18. State each
item as done or n/a in the hand-back.

## Waits and time
- [ ] No polling, sleep loops or guessed timeouts in code or tests. Every wait
      has an event that ends it, including the failure path (peer death,
      producer exit, descriptor close). A test that would hang on a regression
      instead of failing is a finding: give it the event that makes it fail.
- [ ] Queue scripts use qlib.sh (`q_wait_line`, `q_step`, `q_guest`), never
      `pwait "$1"` on an argument.
- [ ] No magic constants; bounds come from a named, documented source.
- [ ] Atomics where they suffice; every lock has a stated reason; lock order
      written down for new locks.

## Correctness traps seen before
- [ ] No path-based operations where an identity exists (unmount by fsid in
      the "FSID:a:b" text form, fget by descriptor, vnode not name). No lookup
      that follows links on a privileged path.
- [ ] Every undo/cleanup result is checked; a failed undo fails closed.
- [ ] No use after ownership transfer (descriptor handed to a constructor).
- [ ] Concurrent instances of the same thing (two sessions, two queues, two
      jails) cannot see or undo each other's state.
- [ ] Copyout/copyin never under a mutex or a global sx held across a fault.
- [ ] Errno order matches FreeBSD's for existing paths (preserve the illusion).

## Tests
- [ ] Each new pin shown RED on a kernel/library without the fix (red tree
      named and hashed), and green at the tip. State any pin that cannot be
      red and why.
- [ ] Failure reasons are one line (ATF shows a multi-line reason as broken).
- [ ] Tests find processes by descriptor or pid, not by title or name, or the
      title is unique to that role.
- [ ] Branch-vs-dev pair for every suite the change touches, same kernel
      config, same load window; every branch-only failure root-caused.
- [ ] Bazel needs recorded in an issue file (no Bazel edits).

## Text
- [ ] Comments and manuals say what the code does now (no stale claims, no
      overclaims about locks held or invariants).
- [ ] Manual `.Dd` updated; design rev and title updated; line cites current.
- [ ] Commits each build (no broken intermediate commit; squash fix-ups on
      unpushed branches). Commit trailer: only
      `Co-Authored-By: Claude <noreply@anthropic.com>`.
- [ ] /usr/src untouched; owner drafts not in the diff.

## Guest runs (added 2026-12-19 after several silent setup failures)
- [ ] Every run's result is read from its .out/serial.log (a run of a few
      seconds booted nothing); exit codes of wrappers pass the run's real
      status through (no `|| true`, no rc of an echo).
- [ ] The dev side of a pair runs only suites that exist in the dev stage;
      branch-only suites are dropped there and listed in the evidence table.
- [ ] Stages carry test programs from one checkout, or TESTS_SRC_ROOTS names
      every checkout of a deliberate overlay (red kernels' fixture .ko too).
