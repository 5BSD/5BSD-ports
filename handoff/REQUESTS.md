# Kernel requests from the ports machine

The ports machine adds an entry here (on branch `handoff/second-machine` of
5BSD-ports) when a port needs a kernel or base change, a build artifact, or a
record from the kernel machine. The kernel machine answers under the entry
and lands base changes on src `dev` through its integration batches; the ports
machine never merges into src `dev`.

Do not describe an unfixed security defect here (the repository is public):
write "security-sensitive, details sent privately" and give the issue a short
neutral name.

Entry form:

```
## R<n> (<date>) <short title>
Port: <port/branch>
Need: <what, and why the port needs it>
Blocks: <slice>
Status: open | taken (<branch>) | landed (<dev merge hash>) | declined (<why>)
```

## Already owned by the kernel machine (no entry needed)

The committed parts are in the snapshot branch `ports-kernel/2026-12-24`
(5BSD/5BSD); the branch names below are the kernel machine's local names.

- KB1 `kern/rdom-e4a-1b`, KB2 `fix/vm-provider-knob-batch`, KB3 memory flip
  (amd64 only), KB4 rctl picks, KB5/KB6 tests: into p5 or later.
- NS0/NS1 (`test/netstack-ns0`, `kern/netstack-ns1`, pins, eth-unr fix):
  int/2026-12-23-p4, evidence running.
- `kern/capprotect-cp1`: next batch.
- SPIRE base slices: SP-B1 (SwitchBoard skips an invalid exec-only Apps
  entry), SP-B4 `LOCAL_PEERTOKEN`, SP-B2 daemon `--protect` (design first,
  after CP1).
- `fix/hwpmc-amd-v2-bhyve` in the guest stages (unblocks bhyve guests on AMD
  Zen 4+ hosts, needed for the Envoy clean build there).
- OpenStack broker/VIF base slices (NS2..NS6, NB0-NB2, SB1, BV1) on
  `openstack/fabric-provider`.

## Requests from the kernel machine to the ports machine

### K1 (2026-12-27) publish 5BSD's pkg, with its epoch, in the 5BSD-ports catalogue
Port: ports-mgmt/pkg (`fix/pkg-port-epoch`, tip after review 1 lows, based on main
13fcbbe3c7e; pkg is base tooling, so the kernel machine made the port change)
Need: merge `fix/pkg-port-epoch` into main, and build and publish
`pkg-2.9.4,1` in every 5BSD-ports catalogue (today's catalogue at
/usr/5bsd-packages/ports has no pkg at all; install media add pkg by hand to
the 5BSD-base media generation). Why: 5BSD's pkg keeps its database at schema
1000, which a stock FreeBSD pkg cannot open, and pkg's self-upgrade picks the
newest pkg in any enabled repository regardless of priority, so an enabled
FreeBSD-ports replaced 5BSD's pkg and broke every pkg command on the owner's
laptop (issue 2026-12-27-pkg-base-vs-freebsd-ports-pkg-db-version). Keep
PORTEPOCH on every later pkg update (2.10 and on); if FreeBSD ever sets a
PORTEPOCH on ports-mgmt/pkg, raise ours above it. (The schema 1000 part of
this paragraph is history since K2: 5BSD's pkg uses FreeBSD's schema again.)
Blocks: installed systems receiving pkg updates from a 5BSD repository.
Status: open (superseded by K2 for the version to publish: publish
`pkg-2.9.4_1,1`, not `pkg-2.9.4,1`)

### K2 (2026-12-28) publish pkg-2.9.4_1,1 (FreeBSD's database schema again)
Port: ports-mgmt/pkg (`fix/pkg-schema-realign`, based on `fix/pkg-port-epoch`
75bff0cbf05, which it contains; pkg is base tooling, so the kernel machine
made the port change)
Need: merge `fix/pkg-schema-realign` into main (it brings K1's epoch with it)
and build and publish `pkg-2.9.4_1,1` in every 5BSD-ports catalogue. Why:
5BSD's pkg is back on FreeBSD's schema 42, so a stock pkg can read a 5BSD
machine's database again; on first open, 2.9.4_1,1 converts a database left
at 5BSD's former schema 1000 back (design 5bsd-designs/pkg-schema-realign.md).
Keep on every later pkg update: PORTEPOCH (raise it above any FreeBSD
epoch), and `pre-patch` check-schema-aligned.sh (no patch may change the
database schema, its migrations, the bundled SQLite build or a catalogue
schema). Upstream schema migrations (43 and later) now apply unchanged; no
renumbering. Carry pkgdb_downgrade_5bsd (files/patch-libpkg_pkgdb.c) forward
on every pkg update: a machine installed before 2026-12-28 is still at schema
1000, and if it skipped 2.9.4_1,1, a later 5BSD pkg without the conversion
would itself refuse its database ("database version 1000 is newer than and
incompatible"), the laptop failure again. The conversion costs nothing at run
time. This replaces the earlier "drop it at the next upstream pkg release"
(coordinator decision 2026-12-28 after review 1 M2; the owner is being told).
Do not drop it without an explicit owner decision that states this
consequence.
Blocks: installed systems whose database is at schema 1000 (every machine
installed from a stick before 2026-12-28).
Status: open
