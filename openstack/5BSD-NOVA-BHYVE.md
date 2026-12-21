# Nova on 5BSD: bhyve integration notes

These notes describe the Nova 34.1.0 source and libvirt 12.9.0 selected by the
ports tree. Nova's bhyve type and libvirt integration changes are packaged,
but nova-compute remains unqualified: OS-C5 timed out in nova-api before
compute inventory checks, and the QEMU/TCG guest could not load vmm(4). This
is a porting inventory, not a claim that VM launch, networking, migration, or
console access works on 5BSD. Recheck the claims when either version changes.
Normal 5BSD build and publication rules continue to apply.

## Current groundwork and guardrails

The port carries small patches for nmdm character-device XML and the default
bhyve connection URI. Nova's `nova/conf/libvirt.py` still excludes bhyve from
`virt_type`, and `LibvirtDriver.__init__` in `nova/virt/libvirt/driver.py`
still rejects non-Linux hosts. The URI branch does not authorize bypassing
those guards. Libvirt documents `bhyve:///system` and, since 12.9.0,
`bhyve:///session`; session mode has separate requirements and limits.
Connection selection is not a privilege-separation design.

Source: [libvirt bhyve driver](https://libvirt.org/drvbhyve.html#connections-to-the-bhyve-driver).

## Libvirt memory reporting

The libvirt port tolerates an absent legacy `vm.stats.vm.v_cache_count` by
reporting zero cached memory; missing required counters and permission failures
remain errors. Focused tests exercise both absent and present cache counters and
error paths. An isolated build of the patched 12.9.0 source ran an unprivileged
`virtbhyved` session with temporary XDG paths. A `nodememstats` request over
`bhyve:///session` returned all four memory fields, with cached memory zero on
this host. The daemon was stopped afterward; no package was installed.
Its startup log also reported `/dev/mem` permission denial while obtaining a
kvm descriptor for reconnect, plus unsupported MSR/TSC probes. The memory
RPC still succeeded, but guest reconnect and management are not established.
This does not establish behavior with the compatibility sysctl present, under
capability confinement, or as part of a Nova service or running guest.

## Disk devices and naming

The historical Xena fork places bhyve in Nova's KVM/QEMU disk-default path.
For x86 CD-ROM this selects IDE, whereas libvirt's bhyve AHCI path uses SATA.
Its virtio-blk path accepts disks, not CD-ROMs. A proposed implementation must
validate the combination of device type and bus, not merely membership in a
hypervisor-wide bus list. Separate support for virtio-scsi/CTL, NVMe, network
storage, encryption, snapshots, and hotplug must be demonstrated before those
features are exposed.

Nova's `nova/virt/libvirt/blockinfo.py` has independent selection paths for
image metadata and osinfo, ISO roots, BDMs, config drives, and legacy and
stable rescue. `get_rescue_bus` currently validates the bus for a hypervisor
without validating it against the requested rescue device. Cover every path,
including unsupported explicit values, and preserve existing hypervisor
behavior. Handle unsupported disk types explicitly rather than silently
coercing them into an ordinary disk.

Nova's standard SATA target prefix is `sd`, whereas libvirt examples also
use `hd`. In libvirt's bhyve domain post-parser the target name is parsed to
an index used for the SATA controller/unit address. Thus `hda` and `sda` can
map to the same address even though Nova's `has_disk_dev` compares different
strings; partition-suffixed names can likewise parse to the same index. A
port needs collision-aware allocation and validation against all other SATA
targets, including preassigned names, plus explicit policy for target names,
custom `disk_prefix`, and partition suffixes. Do not report success merely
because XML is schema-valid; libvirt address assignment and behavior need
coverage.

Sources: Nova 34.1.0 `nova/virt/libvirt/blockinfo.py`; libvirt 12.9.0
[`bhyve_domain.c`](https://github.com/libvirt/libvirt/blob/v12.9.0/src/bhyve/bhyve_domain.c)
and [`virutil.c`](https://github.com/libvirt/libvirt/blob/v12.9.0/src/util/virutil.c);
[libvirt bhyve examples](https://libvirt.org/drvbhyve.html#example-config).

## Image format and growth

Nova's `images_type=default` chooses Qcow2 when `use_cow_images` is true;
that option defaults to true. The Flat backend can also preserve qcow2 when
`force_raw_images` is disabled. The libvirt 12.9.0 bhyve AHCI and virtio-blk command paths accept file or
storage-volume XML sources and pass the resolved source path to the
hypervisor. An isolated libvirt 12.9.0 `domxml-to-native` test accepted both
raw and qcow2 XML and emitted the same `virtio-blk` source path without format
translation. The 5BSD bhyve source uses direct file reads and writes, so a
qcow2 container would be presented as disk bytes. No guest was started. The
paths also reject a direct block-type XML source; do not assume Nova volume or
QEMU qcow2 overlay semantics are suitable. Establish and enforce a supported
image/backend matrix at both creation and use, including existing images and
volumes. Preserve upstream untrusted-image inspection and validation; a
conversion utility does not replace those controls.

The historical fork silently returns from `nova/virt/disk/api.py:extend` for
bhyve. Do not carry this forward: it can leave the image smaller than the
requested capacity. A local temporary raw image was grown from 1 MiB to
2 MiB using `qemu-img resize -f raw` and verified by `qemu-img info`; a
separate image with a nonzero marker survived raw-to-qcow2-to-raw conversion
and `qemu-img compare`. These checks establish only local tool behavior, not
Nova's inspection and execution, guest filesystem growth, privilege model,
or bhyve boot.

Sources: Nova 34.1.0 `nova/conf/compute.py`, `nova/conf/libvirt.py`,
`nova/virt/libvirt/imagebackend.py`, `nova/virt/images.py`, and
`nova/virt/disk/api.py`; libvirt 12.9.0
[`bhyve_command.c`](https://github.com/libvirt/libvirt/blob/v12.9.0/src/bhyve/bhyve_command.c).

## UEFI firmware

Nova 34 configures UEFI in its KVM/QEMU branch, so bhyve does not yet receive
firmware selection from `hw_firmware_type`. In an isolated unprivileged libvirt
session, a domain without a loader was rejected. XML conversion with an
explicit installed BHYVE_UEFI.fd produced a bootrom argument; automatic EFI
selection failed with an empty temporary firmware directory and succeeded after
both firmware and variable-store templates were made available there. The
production firmware directory has not been verified.

Defining a test domain selected the firmware and a per-domain NVRAM path but did
not create the variable-store file. With a temporary test file at that path,
normal undefine refused, `--keep-nvram` preserved it, and `--nvram` removed it.
No guest was started; firmware startup, variable-store creation and recovery,
and authorization remain untested.

## Console allocation

Libvirt's nmdm XML supports an explicit master/slave pair. The libvirt 12.0
bhyve test `bhyvexml2argv-console-master-slave-not-specified` also specifies
neither endpoint and expects libvirt to generate paths from the domain UUID.
The 12.9.0 bhyve domain post-parser still fills both paths when master is
absent. The ports XML patch supports both absent or two absolute paths, while
rejecting a partial pair. It does not verify that explicit paths identify the
same nmdm pair or manage ownership or lifecycle.

The auto-generated name in that post-parser uses the same domain UUID for each
unspecified nmdm device; do not assume that multiple automatically named
serial ports are distinct. Define and test allocation, uniqueness, cleanup,
concurrent lifecycle, client access, permissions, and recovery before
exposing consoles. The historical use of a numeric instance ID and auxiliary
console service is not evidence of a safe lifecycle.

Focused tests of extracted Nova serializer/test classes with real lxml passed
for explicit and unspecified serial and console endpoints and malformed
paths; generated minimal domains also passed the libvirt 12.0 RelaxNG schema.
This was not the full Nova suite, libvirt execution, or a running guest.

Sources: libvirt 12.9.0
[`bhyve_domain.c`](https://github.com/libvirt/libvirt/blob/v12.9.0/src/bhyve/bhyve_domain.c),
libvirt 12.0.0
[`bhyvexml2argv-console-master-slave-not-specified.xml`](https://github.com/libvirt/libvirt/blob/v12.0.0/tests/bhyvexml2argvdata/x86_64/bhyvexml2argv-console-master-slave-not-specified.xml),
and [character-device XML](https://libvirt.org/formatdomain.html#nmdm-device).

## Capabilities, hotplug and networking

The libvirt 12.9.0 bhyve hypervisor callback table does not register domain
attach/detach device or migration callbacks. This is source evidence for that
version, not a runtime test or a claim about every future backend. Nova's
libvirt capabilities are largely generic. A ports patch now declines several
unsupported bhyve capabilities and rejects volume/interface attach and
detach and volume extension before those paths have side effects. Focused
extracted-method tests pass; the full Nova suite has not run. Audit the
remaining capabilities before enabling the type. In particular, `attach_volume` connects
the volume before `get_info_from_bdm` and starts its attach-failure cleanup
only later. A new validation exception at that point can leave a connected
volume; unsupported requests must be refused before side effects, or all
intermediate failures must be cleaned up. Do not assume cold attachment,
volume expansion, snapshots, suspend, or migration works without separate
backend evidence and tests.

The old fork also globally changes Neutron's VIF creation delegation. Nova
34 rejects `binding:vif_type=bridge` in both `nova/network/neutron.py` and
`nova/network/os_vif_util.py`, and `_create_guest_with_network` only waits for
Neutron plug events for KVM/QEMU. Rendering a libvirt bridge XML element alone
does not provide Neutron networking. Design VIF lifecycle, event readiness,
cleanup, and authorization together with the Neutron agent and 5BSD service
model; do not disable transaction checks or privilege separation.

Sources: Nova 34.1.0 `nova/virt/libvirt/driver.py`,
`nova/network/neutron.py`, and `nova/network/os_vif_util.py`; libvirt 12.9.0
[`bhyve_driver.c`](https://github.com/libvirt/libvirt/blob/v12.9.0/src/bhyve/bhyve_driver.c).

## Host CPU map

Nova's `Host.get_online_cpus` uses libvirt's `getCPUMap`. Libvirt 12.9.0
registers this callback for bhyve; on FreeBSD its `virHostCPUGetOnlineBitmap`
constructs a contiguous all-set bitmap of `hw.ncpu` bits, assuming all CPUs
are online. Do not equate a CPU count with the set of CPU IDs without
checking sparse IDs and the deployment's CPU-set/jail allocation scope. The
historical fork makes the same all-contiguous assumption via `os.cpu_count()`
and discards the map entirely; do not adopt it as a fix.

5BSD kernel source initializes immutable system cpuset 0 from `all_cpus`;
this is a candidate source of exact host CPU IDs. The lookup checks jail
visibility, so a jailed caller cannot assume it can read that system set.
Whether host-wide, jail-root, or service-effective CPUs should be advertised
is an allocation-policy question and must be resolved before relying on it.

A Nova-only reader candidate uses the system set 0 mask, sized using
`kern.smp.maxcpus`, and fails when the set cannot be read. It has focused
synthetic sparse-mask/error tests and a native C cross-check; it is not ready
to integrate. In a native `cap_enter` child test, querying system set 0 and
the caller's root set both failed with ECAPMODE; querying the caller's own
effective mask succeeded. Kernel `cpuset_lookup` also hides ancestor sets
from jailed callers. Do not remove these restrictions to make Nova start.

Neither the system set nor Nova's own effective mask alone establishes the
CPUs available to guest VCPUs. With no explicit shared or dedicated CPU
sets, Nova's `_get_vcpu_available` uses online CPUs for VCPU inventory; it
also validates configured sets against the reported IDs. Libvirt's bhyve
process is launched by libvirtd, potentially in a different CPU set from Nova.
Libvirt can pass vCPU pinning to bhyve, which applies it to vCPU threads. A
system-wide mask can overstate what the guest can use; Nova's process mask can
understate or otherwise misrepresent the hypervisor's allowance. Establish an
authoritative, kernel-enforced allocation contract for the actual guest
launch context, communicate it to the confined Nova service, and test it
before using it for scheduler inventory. Avoid fabricating CPU identities or
assuming the two services share the same set.

Sources for this distinction include Nova 34.1.0
`nova/virt/libvirt/driver.py` (`_get_vcpu_available` and `_get_pcpu_available`),
libvirt 12.9.0 `src/bhyve/bhyve_process.c` and `bhyve_command.c`, and 5BSD
`sys/kern/kern_cpuset.c` and `usr.sbin/bhyve/bhyverun.c`. Source reading is
not a live proof of guest placement.

A read-only C probe of `cpuset_getaffinity` and sysctls on this host returned
`hw.ncpu=16`, `kern.smp.cpus=16`, `kern.smp.maxid=15`, and root, assigned,
process masks and system cpuset 0 of CPUs 0–15. Running that probe as a child restricted to
CPU 0 produced a process mask containing only 0 while root and assigned masks
remained 0–15. This demonstrates that root and effective masks differ; it
does not decide which mask Nova should report or establish behavior for sparse
IDs, named cpusets, jails, or changing CPU state. Creating a named child set
for a further probe failed with EPERM, so that case was not tested. An
adequate solution must choose semantics with the deployment model, handle
mask sizing/ERANGE and errors, and verify IDs and topology in guests or other
suitable isolated environments. Avoid replacing unknown topology with a
fabricated 'no hyperthreading' result.

Sources: Nova 34.1.0 `nova/virt/libvirt/host.py`; libvirt 12.9.0
[`virhostcpu.c`](https://github.com/libvirt/libvirt/blob/v12.9.0/src/util/virhostcpu.c)
and [`bhyve_driver.c`](https://github.com/libvirt/libvirt/blob/v12.9.0/src/bhyve/bhyve_driver.c);
5BSD `sys/kern/kern_cpuset.c` and `cpuset_getaffinity(2)`.

## Outstanding evidence

Before enabling the driver, obtain and record:

* Full Nova unit and integration results on the selected dependency versions,
  including regressions for existing hypervisors, failure cleanup, malformed
  input and truthful capability reporting.
* Actual libvirt parsing and command generation for representative raw disk,
  SATA CD-ROM, config-drive, ISO-root, naming collision and invalid request
  cases, plus policy tests for unsupported operations.
* An isolated 5BSD test environment for guest create, boot, network readiness,
  console access, shutdown and deletion, including failures and concurrency;
  separately test any supported volume and image lifecycle operations.
* Verified host CPU, memory, topology and hypervisor reporting; native
  privilege separation, service accounts and lifecycle; the full image and
  storage security model; and interoperability with the chosen Neutron
  backend. Keep package, kernel and hardware identity checks intact.

No package installation, guest boot or service deployment was performed
in this investigation.

## Decisions for the owner (2026-12-19)

This section records the initial choices considered for nova-compute. The
owner's accepted decisions below supersede the earlier refusal of migration.
The control-plane services (nova-api, nova-conductor, nova-scheduler) do not
depend on these compute choices and are qualified separately in README.5BSD.

### C1. Compute driver shape

* **A. Nova's libvirt driver with virt_type=bhyve (selected).** Uses
  the tree's devel/libvirt 12.9.0 bhyve driver; Nova changes are the
  guards already in the port (refuse hotplug and volume extension
  before side effects) plus the disk/bus, firmware, console and CPU-map
  work recorded above. Live migration is required by the owner, so the
  current libvirt migration gap still needs implementation and qualification.
* **B. A separate out-of-tree Nova bhyve driver** driving bhyve(8),
  bhyvectl(8) and vmm(4) directly.  Full control of the lifecycle, no
  libvirtd; much more code to write, review and keep current with Nova.

### C2. Privilege model of nova-compute

* **A. libvirtd is the only privileged component (recommended with C1 A).**
  nova-compute runs as the nova account and talks to virtbhyved over its
  socket; image and instance directories are owned by nova; VIF plugging
  goes through the network broker of 5BSD-NETWORKING.md N2.  Nova's few
  privsep calls (file ownership, disk image resize, mounts for file
  injection) are either disabled for bhyve (file injection) or served by
  a narrow broker operation.
* **B. oslo.privsep as is** keeps full root on FreeBSD (no capabilities);
  not acceptable.

### C3. VIF contract

Depends on 5BSD-NETWORKING.md N1.  With N1 A: a new 5BSD VIF type (not
re-enabling the Linux "bridge" type that Nova 34 rejects) with an os-vif
plugin that asks the network broker to create and attach the tap, and a
Neutron plug event for bhyve so the guest starts only after its policy is
in place.

Recommendation: C1 = A, C2 = A, C3 as above once N1 is decided.

## Owner decisions (2026-12-19)

The owner accepted **C1 = A** (Nova's libvirt driver with virt_type=bhyve),
**C2 = A** (only libvirtd is privileged; nova runs as its own account; VIF
plugging goes through the 5BSD-NETWORKING.md N2 broker) and **C3** (a new
5BSD VIF type with an os-vif plugin that uses the broker, and a Neutron
plug event so a guest starts only after its policy is in place), with one
change: **migration must be supported**, not refused, because 5BSD's bhyve
has live migration.

### Migration plan (replaces the "refuse migration" guard)

What 5BSD bhyve provides (usr.sbin/bhyve/migration_*, bhyve(8) -R and the
migrate control command, bhyvectl(8) --migrate-fd): a versioned source/
destination session protocol over an already connected stream descriptor
(handshake, capability/topology and device-eligibility checks, iterative
pre-copy with dirty tracking, fenced stop-and-copy, challenge-bound commit
and release, source rollback, recovery journal), with TLS credentials
supplied by descriptor (--migrate-certificate-fd/-key-fd/-trust-fd,
--migrate-peer-sha256).  The destination is a bhyve started with -R fd,
configured like a fresh boot and held fenced until commit.  Guest memory
and device state move; disk contents do not (the source storage root is
checked, not copied), and passthru devices refuse migration.

Pieces to build, in order:
1. libvirt: register the bhyve driver's migration callbacks
   (domainMigrateBegin3Params/Prepare3Params/Perform3Params/Finish3Params/
   Confirm3Params) in src/bhyve: Prepare starts the destination bhyve with
   -R on an accepted connection; Perform runs the source migrate command
   (bhyvectl --migrate-fd with the host's credential descriptors); Finish/
   Confirm map the protocol's commit/release and rollback to libvirt's
   phases, and the recovery journal to libvirt's job recovery after a
   daemon restart.  Peer authentication is the TLS credential set; the
   plaintext Unix mode is for tests only.  Capabilities report migration
   only when bhyve has snapshot support.
2. Nova: keep virt_type=bhyve on the libvirt live-migration path
   (live_migration, pre_live_migration, post_live_migration_at_destination,
   rollback_live_migration_at_destination); report shared instance storage
   as required (block migration refused until a storage transfer exists:
   ZFS send of the instance dataset is the candidate); cold migrate/resize
   use Nova's existing copy-and-boot path, which needs no hypervisor
   support.  The migration flags Nova passes are checked against what the
   bhyve driver implements.
3. Networking: on the destination, pre_live_migration asks the network
   broker to create and attach the port's tap with its policy before the
   destination bhyve starts (-R), Neutron's port binding moves with the
   migration (multiple port bindings), and the source port is unplugged
   only after commit.  This is the VIF contract (C3) applied twice.
4. Tests: libvirt's bhyve migration callbacks over the protocol's in-process
   transport, then two-guest nested runs once nested bhyve is available in
   the guest tier.

Hotplug and volume extension stay refused: bhyve has no PCI device hotplug
and libvirt's bhyve driver registers no attach/detach callbacks; the only
hotplug present is virtio-scsi's LUN change event, which could later carry
Cinder volume attach to a virtio-scsi controller.
