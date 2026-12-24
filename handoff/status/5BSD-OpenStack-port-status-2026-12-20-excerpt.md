# OpenStack port: status for handoff (2026-12-20)

The coordinator completed OS-C5 on 2026-12-21 and recorded the Nova API
server-create timeout. Follow-up work has since produced a current test-kernel
stage and new QEMU netstack evidence (see the latest dated update below).
Compute remains unqualified. Nothing from this work is pushed, published or
installed on the host. Preserve the owner's uncommitted source drafts in
`/usr/src`.

## Where the work is

| Item | Location |
|---|---|
| Ports worktree | `/usr/obj/5BSD-ports-openstack`, branch **`openstack/finish`**, tip **`82a3e9430cf`** |
| Commits | **69 commits** ahead of origin/main (first `4bb08ac0361`, tip `82a3e9430cf`), all unpushed; every message ends with only `Co-Authored-By: Claude <noreply@anthropic.com>`. origin/main has moved since the branch point (it now includes security/spire at `53c964413a9`). Rebase and publish are deferred until the broker/VIF scope boundary is approved. |
| Work area | `/usr/obj/5BSD-openstack-work`: `distfiles/`, `fbsd/`, `guest-input/`, `guest-stage/`, `overlay/` (host staging root), `packages/`, `pkgcache/`, `pkgdb/`, `logs/` (incl. `cleaned.log`), `runs/<RUN>/serial.log`, `prebuilt-merged/` (reusable package set, provenance in `prebuilt-merged.README`) |
| Port docs | `openstack/README.5BSD` (status, qualifications, limits, /proc sweep), `openstack/5BSD-NETWORKING.md`, `openstack/5BSD-NOVA-BHYVE.md` (bhyve integration notes and open items), `openstack/SOURCE-INVENTORY.md` |
| Guest tests | `openstack/tests/`: `guest-keystone-placement.py`, `guest-neutron-api.py`, `guest-glance-api.py`, `guest-nova-api.py` (`--compute` for nova-compute), `guest-package-closure.sh`, `osguest.py`, `run-unit-expected.py`, `check-service-deps.py` and the other `check-*.py` |
| Harness and helpers | `tools/` in the worktree (`q-guest-compute.sh`, `pc-overlay`, `port-args.json`, `host-make.conf`, `options.conf`) |
| Main ports checkout | `/usr/obj/5BSD-ports` is on `k8s/worker-builders` and holds the owner's uncommitted ESP-IDF work: **never touch it**; work only in worktrees |
| Kernel/source work | `/usr/src` has the owner's uncommitted if_bridge/BSDNetwork and other changes. The OpenStack work added `tests/sys/net/netstack/{Makefile,ns0_pins_test.c}` and one `tests/sys/net/Makefile` registration; keep all other dirty files intact. |

Rules (from /home/koryheard/AGENTS.md): tests only in QEMU guests through
`/usr/obj/5BSD-queue/qlib.sh` `q_guest` (fair-slot), one guest at a time for
this work; heavy builds through `q_build`; unique step names on the status board
(`sh /usr/obj/5BSD-queue/q-status.sh`); log removals.

## Owner decisions that bind this work

- 2026-12-19 (memory `openstack-decisions-2026-12-19.md`):
  - N1: a native 5BSD ML2 mechanism driver plus agent (if_bridge, tap, pf anchors); neutron-server API-only first.
  - N2: a narrow, typed, privileged network broker over a SwitchBoard channel, callers authorized by audit token.
  - C1: Nova's libvirt driver with `virt_type=bhyve`, and **live migration must work** (5BSD bhyve has live migration; do not guard it out).
  - C2: only libvirtd privileged; nova unprivileged; VIFs through the broker.
  - C3: a new 5BSD VIF type, an os-vif plugin and a Neutron plug event.
- 2026-12-20: py-networkx extras (GDAL, GRAPHVIZ, MPL, NUMPY, PANDAS, PYDOT, SCIPY) and py-pydot's Graphviz are off-by-default options (may be enabled later). The agent applied the same to devel/py-websockify NUMPY by analogy (reported to the owner).
- 2026-12-20: message bus is RabbitMQ (multi-node needs it).
- 2026-12-20: the broker is to be built into **BSDNetwork** (the existing `system.Network` provider), not a new daemon. Its design is
  `/home/koryheard/5bsd-designs/network-stacks-and-broker.md` rev 1.3a, **READY after four review rounds**
  (`reviews/network-stacks-and-broker-review-1.md`). On 2026-12-21 the owner directed implementation and accepted the recommended answers for Q1-Q9, Q12 and Q14. Q10 remains owner draft first, then OC-1 and NB1 in review; the owner draft is present as uncommitted `/usr/src` changes and must be preserved. Q11: T0 failed, so VM boot/migration qualification needs physical hosts; Q13: v1 uses `force_config_drive`.
- No nova-compute, Neutron agent or other process running as root except libvirtd (C2). No broker stand-in.

## Qualified (guest runs, rc 0, VM_CLEAN)

| Service | Run | What was shown |
|---|---|---|
| Keystone, Placement, cotyledon, os-resource-classes, os-traits | OS-P12-7 | rc.d services, token issue/validation, Placement API |
| neutron-server (API only), neutron-lib, os-ken | OS-N4 | upstream unit suites from the installed packages (neutron-lib 2329, os-ken 121168; listed expected failures only); on MariaDB 11.8 test DB; no-token 401, member 403 on provider network and port binding, member network create/delete, admin network/subnet/port create/read/delete |
| Glance | OS-G2 | rc.d on SQLite + file store; 401/403 checks; 1 MiB upload, active with matching size and SHA-512, byte-identical download, data removed on delete |
| Nova control plane (nova-api, conductor, scheduler) | OS-V11 | rc.d (API under gunicorn, conductor/scheduler under daemon(8)), waits for RabbitMQ consumers; 401/403 checks; flavors and quotas; server create (microversion 2.37, `networks: none`) accepted, scheduler asks Placement, ends ERROR "No valid host", deletes cleanly. Runs the API-only neutron-server too (Nova calls Neutron on every server show) |

Fixes made at the source on the way (all on the branch): oslo.messaging no
longer reads `/proc/<pgid>/stat` or `/dev/shm` on non-Linux (psutil and
oslo.concurrency lock_path); py-setproctitle `getproctitle()` falls back to
`kern.proc.args`; Neutron and Glance WSGI/rc.d integration; py-ovs and
openvswitch 3.7.2; Nova config sample uses quorum queues and leaves
`rabbit_stream_fanout` off (it made every worker exit); harness fixes (empty
package lists, consumer wait fails on worker exit, logs dumped).

## Nova-compute partial qualification (OS-C3, OS-C5)

- **Packaged:** devel/libvirt 12.9.0 with the bhyve driver and devel/py-libvirt 12.9.0 (versions match; host-staged with a 22-port C closure). nova-compute with an rc.d script (runs as nova, after libvirtd), config sample `compute_driver = libvirt.LibvirtDriver`, `virt_type = bhyve`, `/var/db/nova/instances`; LIBVIRT option (default on) adds py-libvirt and qemu-img (emulators/qemu@tools). py-nova PORTREVISION 3.
- **Nova bhyve guards lifted** (`files/patch-bhyve-virt-type`, commit `35821adf0c0`): `virt_type=bhyve` accepted (libvirt driver starts on FreeBSD only with bhyve); **live migration kept enabled** with migration URI `bhyve+<scheme>://<dest>/system`; disk buses virtio and sata (disk default virtio, CD-ROM sata, other CD-ROM buses refused); host used memory from libvirt `getMemoryStats` where there is no /proc/meminfo; earlier refusals of hotplug and volume extension kept.
- libvirtd uses the port's rc.d; the test grants the nova group the read-write socket (`unix_sock_group "nova"`, 0770, `auth_unix_rw none`).
- **OS-C3** (started 19:36, deadline 14400 s, log `/usr/obj/5BSD-openstack-work/runs/OS-C3/serial.log`, launched from `tools/q-guest-compute.sh`) checks: libvirtd from rc.d (socket waited with kqueue); `virsh` as nova; nova-compute from rc.d sets its Placement inventory; after `discover_hosts` the hypervisor is listed as bhyve, up and enabled with VCPU, MEMORY_MB, DISK_GB; a server create gets an allocation on that host and ends ERROR with a fault other than "No valid host" (or ACTIVE).
- **Open question OS-C3 answers:** whether libvirt's bhyve driver refuses to connect without `vmm.ko`. If it does, record exactly what fails, do not work around it, and qualify everything up to that point.
- Why earlier runs had no result: OS-C1 ran out a shortened 5400 s deadline (guest packaging takes about 2 h at host load 25-30; now 14400 s). OS-C2 failed installing qemu-tools because host staging picked up libfuse3 and libssh; fixed in the port (`fa4833cf808`: tools flavor disables FUSE, libssh, xkbcommon) and the closure script now keeps each package as soon as it installs.
- Completed after OS-C5: updated README.5BSD's Nova compute qualification and
  the py-nova Makefile scope comment; source commit `9847134d1d6`. The
  stale opening and initial migration-decision text in 5BSD-NOVA-BHYVE.md
  were clarified in `82a3e9430cf`.

## Test environment fact (T0)

bhyve cannot run inside our QEMU/TCG guests: the guest CPU (QEMU 11.1.3 TCG,
`-cpu max`, AuthenticAMD with SVM and nested paging) lacks NRIP save; boot logs
"SVM: NRIP Save feature not available" and `MOD_LOAD (vmm) error 6` (OS-C1).
The installed QEMU 11.1.3 TCG accepts the CPU command line but warns that it
does not support the requested `CPUID.8000000A:EDX.nrip-save` feature (along
with several other EPYC features), then drops it. The attempted flag is
`-cpu EPYC,+svm,+npt,+nrip-save`; acceptance of the syntax is not evidence of
working nested virtualization. The host has AMD nested SVM enabled for bhyve
(`hw.vmm.svm.nested=1`), but 5BSD's roadmap calls that path experimental and
still has live L1/L2, active-L2 restore, and soak qualification gates. A bhyve
nested test is a candidate to evaluate; it is not yet a qualified replacement
for the physical VT-x/AMD-V hosts in owner Q11's plan: one host for a
single-host gate, then two hosts and a switch.

## Remaining work

1. Nova-compute is still unqualified. The TCG guest cannot load vmm.ko and
   OS-C5's server-create request timed out before compute inventory checks.
   Resume VM boot/migration qualification only on physical VT-x/AMD-V hosts;
   do not start another focused TCG guest run for the same barrier.
2. Network broker and VIF type: implementation is authorized with the accepted Q1-Q9, Q12 and Q14 answers. Continue through NS0..NS6, SB1 after FSB G-1/F-1.2 on dev, NB0-NB2, BV1 and OS1-OS3; resolve Q10 from the owner's draft, then review OC-1 and NB1. The ML2 mechanism driver and agent (N1), the `bsd_tap` VIF type and os-vif plugin (C3), the Nova wait on Neutron's plug event, and libvirt passing the tap data descriptor to bhyve are in its OS1-OS3 slices. libvirtd, nova-compute and the Neutron agent must run in the foreground under rc.d (the broker grants roles only to a unit's launched main process).
3. Guest boot and live migration on physical hosts.
4. Config drive for v1 (`force_config_drive` with static network data); DHCP and the metadata proxy come later.
5. Open items in 5BSD-NOVA-BHYVE.md: SATA target-name collisions, rescue-path bus checks, UEFI selection, consoles (nmdm), the CPU map, privsep calls for C2.
6. Not established for qualified services: Keystone's, Glance's and Nova's upstream unit suites (test deps not packaged); Glance's other stores (Cinder, S3, Swift, VMware); memcached caching; TLS; upgrades; production MySQL; RabbitMQ clustering; compute-node /proc reads listed in README.5BSD; a harmless eventlet traceback printed by nova-manage.
7. Rebase and publish only after the owner sets the broker/VIF scope boundary
   and the relevant qualification work is complete. No rebase or push has
   been done.

## For the owner's attention

- `tools/options.conf` turns off p11-kit's MANPAGES and DOCS for the test
  staging (gtk-doc can only build that manual from an installed gtk-doc), so the
  p11-kit test packages carry no manual or man pages.
- Host-staging workarounds (build inputs only): devel/glib20 `GI_BOOTSTRAP_PREFIX`
  / `GLIB_BOOTSTRAP_PREFIX` (commit `0f8c8325bdb`, package unchanged);
  libpsl public suffix list from the overlay; p11-kit pkg-config and gtk-doc paths
  from the overlay; py-pygments staged for gtk-doc; libvirt `.pc` build-only
  copies (`tools/pc-overlay`) because libvirt's .pc files hard-code /usr/local.
- The OpenStack work also produced issue
  `/home/koryheard/5bsd-issues/2026-12-20-vm-provider-test-kernel-proof-stage-older-than-ledger.md`
  (vm-provider's test-kernel proof message should name missing knobs and the
  ledger/kernel age mismatch).

## OS-C5 result (2026-12-21)

