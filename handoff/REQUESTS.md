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

## Requests from the kernel machine

The ports machine owns rdom (E4a and the other Kubernetes kernel work) since
2026-12-27. The kernel machine adds entries here when its batches find
something in that area.

## K3 (2027-01-01) rdom CPU bandwidth: n11 reap fix and a long park
Area: kern_rdom_cpu.c, tests/sys/kern/rdom_cpu_test (n11_nested_stress, c11)
Need:
1. Take d595542b250 (c11/n11 reap their workers' children; cut onto the
   kernel machine's p7u batch as test/rdom-c11-reap-p7u bb09613093c). At low
   host load n11 fails 2 of 4 on dev 5e447a7a82a and passes 4 of 4 with it.
2. Under host load 60+, orphaned members of a nested group stayed parked in
   ast_rdomcpu -> sleepq_wait_sig for more than an hour, on dev and on p7u
   alike. Decide whether that is a debt carried to near the 40-bit `used`
   saturation (repaid at quota/period, so hours on the 2.5 ms/20 ms nested
   group) or a lost park wakeup, and add a pin of its own: d595542b250's
   SIGKILL no longer exercises it. Record (pids, runs):
   5bsd-issues/2027-01-01-rdom-cpu-park-wakeup-lost-n11.md on the kernel
   machine; group-state capture script n11-inspect.sh, sent on request.
Blocks: nothing on the kernel machine (n11 is dev's recorded test defect).
Status: open
