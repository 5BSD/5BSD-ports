# FreeBSD libvirt memory-stat regression

After applying the devel/libvirt port patches to libvirt 12.9.0, run on a
FreeBSD/5BSD host with Python 3 and the system C compiler:

    PYTHON=/usr/local/bin/python3.12 ./check-memstats.sh /path/to/patched/libvirt-12.9.0

The harness extracts `virHostMemGetStatsFreeBSD` from that source, compiles it
with minimal libvirt API shims, and tests actual host sysctls alongside injected
results. It checks the requested count, native host values, absent cache
(ENOENT => cached zero), existing cache (page count to KiB), permission denial
on cache, and absence of the required free-memory sysctl. The last two must
remain failures. It must fail against unpatched code when the cache OID is
absent, including its injected missing-cache case. It requires access to normal
host sysctls; it is not a capability-mode test.

This focused test does not build libvirt or invoke its daemon, RPC, or public
API. Before declaring the complete integration working, build the port in a
clean environment and run `virNodeGetMemoryStats` through a bhyve connection on
systems both with and without COMPAT_FREEBSD11, checking that all four fields
are returned and their values use KiB. Exercise the same public API under the
actual service confinement policy, without bypassing it. Verify the Nova host
resource path separately. No guest, host installation, or reboot is necessary
for the focused test.

FreeBSD 14 stable and main define v_cache_count and v_tcached only as zero-valued
compatibility OIDs under COMPAT_FREEBSD11:
https://github.com/freebsd/freebsd-src/blob/stable/14/sys/vm/vm_meter.c
https://github.com/freebsd/freebsd-src/blob/main/sys/vm/vm_meter.c
The libvirt change concerns the FreeBSD implementation; it makes no claim about
NetBSD or OpenBSD sysctl interfaces. Existing nonzero cache values, if present,
are retained and tested with an injected value.

## Public API through an isolated daemon

On a 5BSD/FreeBSD host, after building the patched source with the bhyve and
remote drivers enabled, run:

    ./check-daemon-memstats.sh /path/to/libvirt-build

This starts the built `virtbhyved` under temporary XDG paths, checks all four
fields from `virsh -c bhyve:///session nodememstats`, stops the daemon and
prints the location of its logs. The operator may remove that directory after
inspection. This does not install a daemon, run a guest, exercise capability
confinement, or prove Nova integration. Run on systems with and without the
compatibility sysctl and under the intended service confinement separately.

## bhyve firmware and domain capabilities

With a patched, built libvirt configured with bhyve, run as an unprivileged
user:

    ./check-firmware.sh /path/to/libvirt-build
    ./check-firmware-dirread.sh /path/to/libvirt-build
    ./check-capabilities.sh /path/to/libvirt-build
    ./check-capabilities-dirread.sh /path/to/libvirt-build

These scripts start isolated session daemons with temporary XDG directories;
they do not install libvirt, alter host configuration, or start guests. They
check missing, empty, unreadable and mid-read-error directories; the known
VARS template, hidden entries, default, custom, and symlinked loader names;
and default loader priority. The mid-read tests compile an LD_PRELOAD
interposer scoped to the daemon and check both that the fault was injected and
that the operation failed. This synthetic fault does not reproduce libvirt's
error-reporting internals, so these cases do not check a specific diagnostic.
The scripts stop and wait for their daemons and remove their own temporary
directories; set KEEP_TEST_ARTIFACTS=1 to retain logs and fixtures.

These tests do not validate firmware contents, arbitrary custom template
filenames, privileged system daemons, guest boot, or start-time NVRAM creation.
