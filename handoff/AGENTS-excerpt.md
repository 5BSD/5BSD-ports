# AGENTS.md excerpt for the ports machine (2026-12-24)

Trimmed from the kernel machine's `/home/koryheard/AGENTS.md`: only the build
location, ports and process rules. The recorded-issues list is not copied
(it describes unfixed host defects); ask the kernel machine through
`handoff/REQUESTS.md` when a kernel issue matters to a port.

## 5BSD system build locations

For 5BSD builds from /usr/src, use the standard /usr/obj object root. Build
base and hardware separately, then publish one verified combined repository
under /usr/obj/usr/src/repo. Only complete publication advances latest;
base-only make packages output uses latest-built. Hardware build staging
belongs under /usr/obj, not a second configured update repository. Do not
place installation repositories under the home directory or introduce
home-directory repository overrides unless the owner explicitly requests that
for the current task.

If root privileges are unavailable, prepare the necessary root-shell commands
and explain the OS permission requirement. Do not silently relocate the build
or its published packages to the home directory to avoid that requirement.

Use all available logical CPUs for world, kernel, and parallel compilation.
Worlds built for publication (system-packages, publish-packages, release
media) must use `make buildworld WITH_MALLOC_PRODUCTION=yes`; development
builds keep the default debug malloc, and publication refuses a debug-malloc
world unless `ALLOW_DEBUG_MALLOC=yes` is set for an explicit test publication.
Keep the existing kernel/hardware identity checks. Building and publishing
packages does not authorize installing the upgrade or rebooting the machine.

Use the maintained `/usr/src` targets `system-packages`, `hardware-packages`,
`hardware-packages-check`, and `publish-packages` for hardware integration.
Select the custom ports checkout through `PORTSDIR`; on the kernel machine it
resides at `/usr/obj/5BSD-ports` from `https://github.com/5BSD/5BSD-ports.git`
(the conventional default is `/usr/ports`). The old `5bsd-hardware-ports`
checkout tracks upstream FreeBSD and must not be used for this workflow.
Do not execute historical one-off build/upgrade helpers or use home-directory
source checkouts for new system builds.

## Build frontend integration

On every implementation turn, check whether the changes require updates to
`/usr/src/usr.sbin/bsd-build/build-bsd.c` and its maintained backend targets,
stage/signing/verification helpers, tests, or manual. (For the ports machine
this matters only when a port change alters system build inputs, packaging or
publication; such a change is a kernel-machine request.) Build plans and
results must distinguish bundle signing from verified boot and protection
against compromised root; report only the checks performed.

## Rules carried from the owner's standing decisions

- Tests run only in guests (QEMU, or bhyve once the stages carry the hwpmc
  fix; see HANDOFF.md), never on the host. At most two guests at once.
- Never install packages, upgrade or reboot a host without the owner.
- Commit messages end with `Co-Authored-By: Claude <noreply@anthropic.com>`
  only (no Claude-Session line).
- Never use `git stash` (stashes are shared across worktrees). Never rewrite
  pushed history or force-push.
- Never replace 5BSD-built ports (OpenBSD PF CNI, podman, openjdk21, bazel9,
  ocijail, cri-o, kubelet, kube-proxy, cni) with FreeBSD packages; fix at the
  source.
- Python and OpenJDK are allowed as pinned build-host prerequisites, never in
  base.
- Event-driven waits only (no polling loops), no magic constants, no locks
  where atomics suffice.
- A failure on a branch but not on its control is a regression to root-cause,
  never to mitigate without explanation.

## Branch process

Follow `process.md` and `implementer-checklist.md` in this directory: code
review before guest evidence, evidence once, then an evidence check; small
follow-ups share combined builds; implementers clear the checklist before
asking for review. The queue tools named there (`qlib.sh`, `fair-slot.sh`,
`q-status.sh`, the heavy-build lock) live under `/usr/obj/5BSD-queue` and
`/usr/obj/dq-guest-slots` on the kernel machine; set up equivalents on the
ports machine (copy them if needed through a REQUESTS.md entry).
