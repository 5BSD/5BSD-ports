# OpenStack FSB qualification prerequisites

Updated 2026-12-22. Status: incomplete; no new guest run launched.

## Required order

1. Complete the existing `fix/attach-keeps-libdirs` build, source review and
   branch/red evidence. Current tip: `2b2b91714bc`; queue:
   `/usr/obj/5BSD-libdir-vm/queue-l1.sh`. This is not yet in dev.
2. Integrate the reviewed library-directory fix before FSB qualification.
   Preserve the owner decision: retain library directories only; roles,
   attributes and authority stay stripped, and NO_NEW_PRIVS remains set.
3. Review the isolated FSB test invocation correction in
   `/usr/obj/5BSD-openstack-fsb-followups` (15 calls; base `47ad6f51863`).
4. Build the combined reviewed source and matching guest stage. Do not
   silently overlay a new kernel onto an unverified old SDK/stage. Record
   source identities and any deliberate test overlay with TESTS_SRC_ROOTS.
5. Run the required FSB suites on that stage and a matching dev control;
   inspect capability.log as well as report-verbose.txt and serial.log.
   Resolve remaining failures before declaring FSB ready for SB1.
6. Continue SB1 launch identity/interface integration and OpenStack native
   qualification. Current launch-token/object builds alone do not establish
   FSB or end-to-end Fabric readiness.

## Why a rerun on sF3T is insufficient

DG1-STK retained capability.log reports 12 missing-library messages for
libcapability.so.1. The library exists under sF3T/usr/lib. The owner issue
`2026-12-21-attached-capmode-unit-cannot-load-libraries.md` traces this to
authority stripping at exec attach/follow: rtld receives no authorized
library directories and exits before the fixture starts. The existing fix
is building; no duplicate implementation or queue is needed.

The separate test-shell defect (`atf_check` cannot execute fsb_status as a
shell function) has an isolated correction and host smoke evidence, but
that correction cannot resolve the loader defect.

Evidence: openstack-fsb-libdir-prerequisite-evidence-20261222.json and
openstack-fsb-status-invocation-evidence-20261222.json.

Build frontend impact: this dependency/evidence update changes no build
inputs or publication contract; no build-bsd changes are required. Existing
maintained build/staging/verification targets remain required.
