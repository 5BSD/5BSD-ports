# Network stacks by descriptor and the OpenStack network fabric (design with handoff slices, rev 1.11)

Copyright (c) 2026 Kory Heard <koryheard@icloud.com>

Date 2026-12-20, revs 1.0 to 1.3 (same day); revs 1.4 to 1.9 2026-12-22.
**Rev 1.11 (2026-12-23) corrects text that did not match the code (code review 2, rulings 1 and 2, B-L6): the effective-parameter table in 2.1, `VNIOC_INFO` in 2.4, the IPv6 row of 9.4, and pins NS1-11, NS1-14 and NS6-14. No design decision changes. Rev 1.10 is kept as `network-stacks-and-broker.md.pre-rev1.11`.**
**Rev 1.10 (2026-12-23) records owner answer Q15 (section 15); no other change. Rev 1.9 is kept as `network-stacks-and-broker.md.pre-rev1.10`.**

**Status: READY (design review 1, fix check 3, 2026-12-22). Rev 1.9: fix check 2 (FC2-M1, FC2-M2) is closed below; fix check 3's two Lows concern the slices' OC-13 only and are folded in there. Rev 1.8 is
kept as `network-stacks-and-broker.md.pre-rev1.9`; older revisions are
`.pre-rev1.8` to `.pre-rev1.5`.**

## Rev 1.9: fix check 2

| ID | Finding | Closed by | Section |
|---|---|---|---|
| FC2-M2 | Form (iii) granted the source descriptor's whole minted set, so `VNR_IFOPEN` together with `VNR_IFCREATE*` let a holder open and destroy interfaces it did not create | Form (iii) is scoped to the right the mint uses: `ifnet_create_at` gets the `VNR_IFCREATE` row (only for the interface it creates), `ifnet_open_at` gets nothing, `ifnet_derive_at` gets the source interface's set. The `NetworkStack` functional limit is stated (`ADDR`, `CONFIG`, `HW` stay `EPERM` on client-created interfaces). Pin NB1-25 | 7.4, `CreateStack`, 13 (NB1) |

FC2-M1 (cell reference dropped from a `thread_dtor` handler) is slices-only
(`global-privileges-slices.md` rev 2.5, GP4-OC-1 item 3).

Rev 1.8 status, kept for history:
**Status: rev 1.8: the round-3 fix check (R3F-M1, R3F-M2, Lows) is closed
below. Rev 1.7 is kept as `network-stacks-and-broker.md.pre-rev1.8`; older
revisions are `.pre-rev1.7` to `.pre-rev1.5`.**

## Rev 1.8: round-3 fix check

| ID | Finding | Closed by | Section |
|---|---|---|---|
| R3F-M2 | `NetworkStack` clients (no token; the vnet descriptor's `f_cred` is the fabric worker's unprivileged credential) could not `ifnet_create_at`, and a fabric tap could not be `ifnet_derive_at`'d by a tokenless holder. The slices also copied `td_ucred` instead of the mint's source credential | **Grant form (iii)**: a mint through a `GATEGRANT` source descriptor whose cell is live gets that descriptor's minted set (7.4). The `VNR_IFCREATE[_BASIC]` mint privileges include `PRIV_NET_IFDESTROY` and the 3.6 child-allowlist privileges, so a client's own epair is usable and may be owning. The mint copy is taken from the source credential (slices GP4-OC-1 item 4). `DIOCBINDVNET` needs no grant (5.1: no privilege check at bind). Pin NB1-24 | 2.3, 3, 7.4, 13 (NB1) |

R3F-M1 (cell release under spin locks), R3F-L1 and R3F-L2 are slices-only
(`global-privileges-slices.md` rev 2.4, GP4-OC-1 items 3, 6 and 8).

## Rev 1.7: global-privileges design review 1, round 3

| ID | Finding | Closed by | Section |
|---|---|---|---|
| R3-M1 | The fabric could not mint: `sys_ifnet_create` checks `PRIV_NET_IFCREATE`/`IFDESTROY` on `td` (`if_desc.c:1090-1094`), and 2.3's `vnet_create` checked `PRIV_NET_VNET` on `td`, while the grant covered only the new credential | Option (a), matching rule 1: **every** privilege check of a mint system call runs on the mint credential copy, made with `crdup` at entry and registered as `td_gateop_cred` for the whole call. The checks keep their errno positions. NB1-4 and OC-14 extended | 2.2 rule 1, 2.3, 3, 3.6, 7.4(i), 13 (NS1, NS2, NB1) |
| R3-M2 | libservice keeps a tracked dup of activated tokens, so main still held the `NETWORK` token | New `service_system_token_take()`; gates listed in `inherit` are not activated; libservice is in GP4-OC-1's files; pin NB1-1c | 7.3, 13 (NB1) |
| R3-L1, L2 | Token list and lock; at-use grant scope | A refcounted liveness cell per token: one atomic load per check, no `sys_lock` on the hot path. The at-use grant also requires `cred == td_descop_cred` | 7.4 |
| R3-L8 | 7.3 wording; the fork window | "Main holds no token; fabric authority is reachable only through the fabric worker's protocol". The clear-fork-close window runs single-threaded, before any other thread or worker exists | 7.3 |

R3-L3 to R3-L7 are slices-only (`global-privileges-slices.md` rev 2.3).

## Rev 1.6: global-privileges design review 1, round 2

The owner prefers minimal, upstream-shaped fixes. Rev 1.6 therefore
**simplifies** the `NETWORK` gate path rather than adding to it.
- The fabric worker no longer receives a derived token from main. The
  spawner, forked before `NOPRIVS`, inherits the delivered token and passes
  it to every fabric worker it forks. Main closes its own copy after forking
  the spawner.
- So NB1 needs no `SYS_OP_DERIVE` and no `SYS_OP_REVOKE`. A compromised main
  holds no token at all.
- NB1 depends only on GP4-OC part 1 (`global-privileges-slices.md` rev 2.2):
  the `NETWORK` token, `SYS_OP_ENTER`/`LEAVE`, the mint-credential grant and
  the at-use grant. The rest of GP4-OC (part 2) lands later.

| ID | Finding (round 2) | Closed by | Section |
|---|---|---|---|
| R2-H2 | `SYS_OP_ENTER` held the in-flight count across the return to userland | The context holds a weak pointer plus generation (rev 1.7: a refcounted liveness cell), checked under `sys_lock` at each use; an explicit leave in `exit1()` before `fdescfree` and in exec; fields in the zeroed per-thread region (slices GP4-OC-1) | 7.4, 13 |
| R2-H4 | Which credentials a gate exemption covers | **Simplified:** no gate relaxes capprotect at all. The gate grant is only a `mac_priv_grant`, which capprotect precedes, so a `NOPRIVS` holder of a `NETWORK` token cannot mint (stated; pin OC-14) | 7.4 |
| R2-M2 | The grant applied to every credential checked while entered | The grant applies only to `td_gateop_cred`, the credential the mint code registers around its rule-1 checks | 7.4 |
| R2-M5 | The `VNIOC_SYSCTL` refusal table could not be numeric and failed open | Inverted: an allowlist of the standard value handlers plus an explicit opt-in (`CTLFLAG_VNETDESC`) | 2.4 rule 5, NS1 |
| R2-M6 | `GATEGRANT` descriptors outlived the token | The descriptor records the minting token (rev 1.7: a reference to its liveness cell); the at-use grant requires it live. A unit stop therefore disables privileged operations through fabric-minted descriptors | 7.4 |
| R2-M7 | NB1 reds masked | The image-grant red uses the spawner minting without `SYS_OP_ENTER` under `BSDNETWORK_TESTING`; NB1-1b restated | 13 (NB1) |
| R2-L3, R2-L7 | Exemption text drift; clause order | One definition (slices GP2 item 5): CP1 relaxes (1) and (2), never (3). For a `VNR_SYSCTL` holder, the `SCTL_VNETDESC` branch applies before GP2 item 8a's `NOPRIVS` clause | 2.4, 13 (CP1) |
Rev 1.4 status, kept for history: Review 1 round 1 (H1-H9, M1-M11, L1-L11) closed in rev
1.1; round 2 (N1-N11) in rev 1.2; round 3 (P1-P5, section "Round 3" of the
review file) in rev 1.3. Rev 1.4 folds in the global-privileges audit
(`reviews/global-privileges-audit-2026-12-22.md`) and the owner's answers to
it (Q-A to Q-K, 2026-12-22): see the table below. Owner questions: section
15; Q1-Q9, Q12, Q13 and Q14 answered.** Earlier revisions are kept as
`network-stacks-and-broker-rev1.0.md`, `-rev1.1.md`, `-rev1.2.md` and
`network-stacks-and-broker.md.pre-rev1.4` (rev 1.3a). Author: Claude (design
model). Owner: Kory Heard.

## Rev 1.5: global-privileges design review 1

| ID | Finding (review 1) | Closed by | Section |
|---|---|---|---|
| H1 | GP2 tested only the checked credential, so a `NOPRIVS` parent's fork child (flag set, no shield entry) passed every check on a foreign credential, `f_cred` of the ifdesc swap included | capprotect refuses on (1) the shield, (2) `curthread->td_realucred` carrying `CRED_FLAG_NOPRIVS`, or (3) the checked credential carrying it. CP1 relaxes (1) and (2) only, never (3) for a credential other than the thread's own. `capprotect_noprivs(td)` = (1) or (2). Pin CP1-G6 (GP2-9 in the slices) | 2.2 rule 2, 13 (CP1) |
| H3 | GP4-OC would remove image-id authorization, but 7.4 granted `SYS_GATE_NETWORK` privileges "for a credential whose image holds the gate" | 7.4 rewritten: the 13 privileges are granted (i) at mint, inside a `NETWORK` token's gate operation (`TDP2_GATEOP`, GP4-OC), and (ii) at use, inside a descriptor operation, for privileges in the descriptor's own minted set when the descriptor carries `IFDF_GATEGRANT`/`VNDF_GATEGRANT`. Never by image id. NB1 follows GP4-OC (order, 13; 16) | 7.4, 13, 16 |
| M1 | CP1 C1 was a fixed allowlist, not the descriptor's rights; derived descriptors share `f_cred`, so C2's credential test cannot tell them apart | C1 becomes `priv ∈ td_descop_privs`, the privileges minted for the descriptor's own `ifd_rights` (`ifdesc_privs[]`, the `VNR_*` table). The fixed allowlist stays as a static bound. `PRIV_NET_IFCREATE` and `PRIV_NET_VNET` leave the in-operation set (mints are not operations). CP1-G1 fixed | 13 (CP1) |
| M6 | Capability-mode minters (the fabric worker) could never write through `VNIOC_SYSCTL`: `sys_check_sysctl`'s capability-mode tail refuses the minter's credential | For `SCTL_VNETDESC` requests, `sys_mac_system_check_sysctl` applies only the isolate-set test and skips the capability-mode tail. NS1-7b pins a capability-mode minter | 2.4 rule 4, 13 (NS1) |
| M7 | 2.4 rule 5's "the handler checks the caller" let a vnet-jailed root with `VNR_INFO` read another stack's bpf users | `VNIOC_SYSCTL` refuses (`EPERM`), for reads and writes, every OID whose handler checks a privilege (NS1's grep list; `net.bpf.stats` first). Rules 3 and 4 use `req->cred`, else `req->td->td_ucred`. NS1-7c pins the cross-jail refusal | 2.4 |
| L3, L4, L5 | CP1 red, nesting, CP1-G5 evidence | CP1-G2 second step uses `IFDTEST_PRIV(PRIV_NET_HWIOCTL)`; `curthread_pflags2_set`/`restore` with saved `td_descop_*`; CP1-G5 is a GENERIC-TEST sysctl read inside a vnet jail | 13 (CP1) |
| L6 | NB1-1b red and test switch | Red branch with GP2's flag removed; the test fork is a GENERIC-TEST sysctl read by BSDNetwork under `BSDNETWORK_TESTING` only | 13 (NB1) |
| L11, L12 | Owner-status date; `kern_priv.c:110`; bpf zeroing write | Q14 approval dated 2026-12-22; `:174`/`:128`; `net.bpf.stats` refused (M7) | 1, 2.4, end |
| GP2 implementer | Bit values; bind errno; netlink group delivery | `CRED_FLAG_NOPRIVS` `0x8`, `CRED_FLAG_DESCMINT` `0x10` (NS1 moves at rebase); reserved-port refusals are `EACCES` (`in_pcb.c:969-972`); group privilege checked at subscription, not broadcast, so a `NOPRIVS` broadcaster no longer suppresses delivery (7.4(b) unchanged otherwise; slices GP2 item 8, Q-Q) | 2.2, 13 (CP1) |

The NOPRIVS, gate-token and operation-context mechanisms are specified in
`global-privileges-slices.md` rev 2 (GP2, GP4-OC).

## Rev 1.4: global-privileges audit and owner answers Q-A to Q-K

The audit found that rev 1.3 relies on three `NOPRIVS` properties that dev
does not have:
- `NOPRIVS` is not inherited by fork: only the ptrace shield is
  (`mac_capability_capprotect.c:637-678`).
- `NOPRIVS` is not applied to checks made in kernel threads, because it is
  keyed to `curthread->td_proc` (`:1007-1028`).
- CP1's exemption is not limited to the mint privileges.

The owner accepted every audit recommendation. The `NOPRIVS` credential
property, the netlink sender capture and the other global-privilege fixes
are specified as slices in `global-privileges-slices.md` (GP1-GP8). This
design depends on GP2 and folds GP1 into CP1.

| ID | Finding (audit) | Closed by | Section |
|---|---|---|---|
| GA1 | G-2, Q-C: CP1 would exempt every privilege checked while `ifdesc_ioctl` runs under `f_cred` (`if_desc.c:867-870`, `:901-954`), `PRIV_DRIVER` included (ixl NVM, `if_ixl.c:1983-1990`) | CP1 exempts a marked credential only (C1) for the network-object allowlist, (C2) inside a descriptor operation of that credential (`TDP2_DESCOP`); (C3) an `IFNR_DRIVER` mint is never marked (rule 6, NS1). GP1's test cloner, pins and reds go into CP1 | 2.2, 13 (NS1, CP1), 15 (Q14) |
| GA2 | G-1, Q-A: a `NOPRIVS` process without `NOFORK` sheds `NOPRIVS` by forking; 7.3 wrongly said "inherited by pdfork". BSDNetwork main applies `NOPRIVS` without `NOFORK` (`networkcmp.c:1840-1842`) | `NOPRIVS` becomes a credential property, `CRED_FLAG_NOPRIVS`, inherited by fork and exec (GP2). Rule 2 tests the flag. NB1 depends on GP2. New pin NB1-1b | 1, 2.2, 7.3, 7.4, 13 (NS1, NB1, CP1) |
| GA3 | G-4, Q-B: netlink runs every request in a kernel taskqueue (`netlink_domain.c:409-413`), where per-process `NOPRIVS` never applies | GP2 also refuses netlink commands from a sender that has `NOPRIVS` at send time (sender capture), so 7.4's "`NOPRIVS` processes stay refused" holds | 7.4 |
| GA4 | Draft notes D-2, D-3 | `cred_stack()` never sets the mark; only the mint callers do (rule 4). `VNR_INFO`-only reads give handlers no `req->cred` (2.4 rule 5) | 2.2, 2.4, 13 (NS1) |
| GA5 | NB1's privilege argument | NB1-1 stays `EPERM` after CP1, because mint checks run on an unmarked copy and the caller's credential carries `CRED_FLAG_NOPRIVS`. NB1-1b pins the fork child. NB1 waits for GP2 | 7.4, 13 (NB1) |

## Rev 1.3: review 1 round 3 closure

| ID | Finding (short) | Closed by | Section |
|---|---|---|---|
| P1 | Static MAC entries at VLAN 0 never match on a VLAN-filtering bridge, so unicast floods | With `IFBRF_VLANFILTER`, `IFNIOC_BRIDGE_SADDR/DADDR` key the entry on the member's PVID when `iba_vlan` is 0 and refuse (`EINVAL`) a VLAN not in the member's untagged or tagged set; 7.7 passes PVID 1. Pin NS3-14 with a red that installs the entry at VLAN 0 | 4.2, 7.7, 13 |
| P2 | A `NOPRIVS` process could mark its own mints and escape `NOPRIVS` under CP1 | `CRED_FLAG_DESCMINT` is set only after the mint's privilege checks passed with `NOPRIVS` in force, never for a `NOPRIVS` minter (capprotect hook), never on `jail_socket` socket credentials; `crcopy` clears it unconditionally, each mint sets it after its `crdup`; `KASSERT`s in `proc_set_cred` and `cred_update_thread`. Q14 and CP1 rewritten | 2.2, 13, 15 |
| P3 | pf units exhaustible through many stacks | BSDNetwork keeps a `VNR_INFO` `vnet_open` descriptor per issued stack, watches its hang-up and counts live stacks per label against `stack_max`; `OpenStackPf` only for a live stack of the label; load-time inequality; pin of the `OpenStates`/`DIOCBINDJAIL` charge | 5.3, 7.5, 7.6, 13 |
| P4 | CreateStack clients L2-adjacent on `stack_bridge` | `a` members added with `IFNET_BRM_PRIVATE`; `stack_bridge` carries no host address; residual R15 | 7.5, 7.6, 14 |
| P5 | Text: owner in its subtree; `PR_NETONLY` parent | 2.2 says the owner's subtree includes the owner; `vnet_create` refuses a `PR_NETONLY` parent with `EINVAL` | 2.2, 2.3 |

## Rev 1.2: review 1 round 2 closure

| ID | Finding (short) | Closed by | Section |
|---|---|---|---|
| N1 | Whole-credential re-home plus `prison_ischild` breaks the quarantine flow (tap Q→S move, derive in S, return to Q) | `prison_owner(pr)`: nearest ancestor-or-self that is not `PR_NETONLY`. The move test, the 2.2 ancestry rule and the `jail_socket` descendant rule use the owner's subtree, so moves work among one owner's network-only stacks and never across owners or above the owner. Pins NS1-6, NS2-11, NS2-12; red tree `red/netstack-ns2-ischild` | 2.2, 2.5, 3, 3.5, 7.7, 13 |
| N2 | `ifnet_create_child` mints against SwitchBoard's root credential | The child carries the **caller's** credential (the fabric worker's), so the gate list bounds it, and its rights are limited to a fixed allowlist `INFO|FLAGS|MTU|JOIN|DERIVE|VMOVE|DESTROY` (anything else `EINVAL`); `IFNR_SPAWN` on the parent authorizes creation only. 7.4 and R3 updated. Pins NS2-13, NS2-14 | 3.6, 7.4, 14 |
| N3 | CreateStack's host-side `a` has no creation path | `a` is created with `ifnet_create_child` on a delivered **stack uplink bridge** (`fabric.stack_bridge`, manifest `interfaces`), FLAT-like; without one, `epair` is `EOPNOTSUPP`. Pin NB1-10 | 7.5, 7.6, 13 |
| N4 | `pf_stack_max` unenforceable; unit budget not reserved | Kernel cap `net.pf.bound_units_max` on units bound to one prison, charged at `DIOCBINDVNET` and `DIOCBINDJAIL`, released at close (`EAGAIN` over it); config-load check of the fabric's reservation against the unit space; BSDNetwork counts issuance per session. Pins NS4-10, NB1-15 | 5.3, 7.5, 7.6, 13 |
| N5 | `tunread` sleeps without testing hang-up; freed softc after destroy | `tunread`'s loop returns 0 on `TUN_DYING` or hang-up; the descriptor keeps the softc pointer and hang-up flag, cleared by `tun_destroy` under `TUN_LOCK`; calls enter under `NET_EPOCH`, load the pointer, take busy, leave the epoch; close touches the softc only if the pointer is set. Pins NS5-4 (blocking reader, memguard), NS5-9 | 6.1, 13 |
| N6 | `SCTL_VNETDESC` details | `VNIOC_SYSCTL` builds its own request and wraps `sysctl_root` in `CURVNET_SET(pr->pr_vnet)` (no `req->vnet`); `CTLFLAG_VNET` right after `sysctl_find_oid`; handlers still see `req->td`: rule stated, NS1 greps `CTLFLAG_VNET` handlers for `req->td`; value 4 free; `req->cred` is a KBI change, noted in UPDATING | 2.4, 13 |
| N7 | VLAN hopping from FLAT ports (`M_VLANTAG` reaches the provider wire) | Tenant bridge uses `if_bridge` VLAN filtering (`IFBRF_VLANFILTER`); every member untagged-only with one internal PVID, so tagged input is dropped by `bridge_vfilter_in` (`if_bridge.c:3228` on). New bridge request `IFNIOC_BRIDGE_VLANFILTER`, OC-1 item 7. Pin NB1-16 | 4.2, 4.6, 7.7, 13 |
| N8 | Q14's `cred != p_ucred` exempts a process's own old credentials | Credentials minted for descriptors carry `CRED_FLAG_DESCMINT` (set by `cred_stack()` and by the ifnet and vnet mints, which now `crdup`); `NOPRIVS` exempts only those. Q14 rewritten; slice CP1 | 2.2, 13, 15 |
| N9 | Stale FSB citation and dependency | SB1 cites FSB G-1 and F-1.2, calls `svc_launch_token_image()` (with `launch_jid`) and shares G-1's `launch_execgen` latch; SB1 waits for the FSB slice that lands G-1; libvirtd, nova-compute and the agent must run in the foreground under SwitchBoard (OS1-OS3 requirement on their rc.d scripts) | 7.5, 8, 13, 15 |
| N10 | Undo destroy under the shared detach sx deadlocks | `if_desc.c` drops the sx before any undo destroy; pin NS2-15 under WITNESS | 3.6, 4.3, 13 |
| N11 | OC-1 item 1 placement; span add | Item 1 sits before `bridge_input`'s `GRAB_OUR_PACKETS` loop (`:2973-3047`), ahead of both learning sites (`:2980`, `:2677`); `sc_dying` also checked by `bridge_ioctl_addspan` (`:2017`) | 4.3, 4.6 |

- Owner direction: "Go ahead and finish OpenStack" (2026-12-20); OpenStack
  decisions N1, N2, C1, C2, C3 of 2026-12-19
  (`memory/openstack-decisions-2026-12-19.md`); the per-process stack goal
  (the illusion of an own network stack: descriptors at every level, pf for
  the process, jails and vnets, perhaps a vnet descriptor); coordinator
  2026-12-20: the broker is **BSDNetwork** endpoints, not a new daemon;
  coordinator decisions on review 1 (H1-H9, M1-M11, L1-L11) of 2026-12-20.
- Issue: `/home/koryheard/5bsd-issues/2026-12-19-openstack-network-broker-base-design.md`.
- Builds on: `network-interface-descriptors.md` (ID0-ID2 merged, ID3 in
  implementation), `vnet-and-fib-descriptors.md` (`jail_socket(2)` on dev,
  `SO_RTLOCK` designed), the draft `network-descriptor-bridge-pf.md` and
  `2026-12-17-network-descriptor-shape-followup.md`,
  `launch-authority-reshape.md`, `kernel-identity-and-coalitions.md`,
  `channel-ipc-promotion.md` (through S4b), `dq-supervision-follows-responsibility.md`
  rev 2.3.13 (FSB: the launch token, G-1 and F-1.2), book chapters 15-19,
  and the ports notes `5BSD-NETWORKING.md`, `5BSD-NOVA-BHYVE.md` (read only).
- Source: every citation read at dev `acd963c3153` with `git show
  acd963c3153:<path>`. Owner drafts in the working tree are not the base:
  `sys/net/if_bridge.c`, `share/man/man4/bridge.4`, `sys/sys/capsicum.h`,
  `share/man/man4/rights.4`, `sys/kern/kern_jail.c`,
  `usr.sbin/BSDNetwork/bsdnetwork_probes.h`, `usr.sbin/BSDNetwork/networkcmp.c`.
  OC-1 (4.6) and OC-2 (7.10) list what this design needs from drafted files.
- Nothing was modified in `/usr/src`, built or run; no guest was run.

Marks: **[R]** read in source at the cited line; **[I]** inferred, with the
pin that settles it; **[P]** new design.

## Rev 1.1: review 1 closure

| ID | Finding (short) | Closed by | Section |
|---|---|---|---|
| H1 | Bridge port security not expressible: ARP/REVARP skip pfil, link pfil only on output, non-IP passes with `pfil_onlyip=0`, MAC learned before any filter | Member-input link-layer pfil before learning (OC-1 item 1), `pfil_onlyip=1`, tap members without `IFBIF_LEARNING`, static MAC entries through `IFNIOC_BRIDGE_SADDR/DADDR`; NB1 claims MAC/ARP anti-spoof only with these in; NS0-10 replaced, NS0-11 added | 4.2, 4.6, 5.5, 7.7, 13 |
| H2 | Data descriptor holds `tun_busy` for life; every destroy deadlocks | Per-call busy; a data-descriptor list on the softc, hung up by `tun_destroy` before it waits; pin NS5-8 with a red on the lifetime-busy shape | 6.1, 13 |
| H3 | No capability-mode way to create the vlan or epair uplink in the host stack | `IFNR_SPAWN` and `ifnet_create_child(2)`: a vlan on the parent with a kernel-held tag range, or an epair joined to the parent bridge, created in the parent's stack | 3.6, 7.7 |
| H4 | `VNIOC_SYSCTL` fails in capability mode and on privilege | In-kernel request flag `SCTL_VNETDESC` (the `SCTL_GATED` precedent): authority is `VNR_SYSCTL`; `CTLFLAG_VNET` first, `CTLFLAG_SECURE` against the stack's prison, MAC hook kept; no `td_ucred` swap | 2.4 |
| H5 | `cr_prison` audit incomplete (`prison_flag`, `raw_ip.c:453`, `kern_sysctl.c:2417`, `prison_allow`, non-network vnet-macro users) | Complete table from a stated grep method, every site with a decision; kldload and NFS refused while entered; `prison_net_flag()` | 9.4 |
| H6 | `vnet_enter` lets an unprivileged holder steer set-id programs | An enter by a credential without `PRIV_NET_VNET` sets no-new-privileges; pin NS6-7 | 9.2, 13 |
| H7 | `OpenStackPf` unusable (limits only shrink) or leaks host pf | The client passes its `VNR_PF` vnet descriptor; the PF worker opens, binds, narrows to the scope's commands and returns it; the fabric's own pf opens follow the same pattern | 5.1, 7.6, 7.7 |
| H8 | Membership helpers race container destroy | Softc dying flag (bridge, lagg, vlan) set under the driver lock before the purge; helpers and name paths refuse; pin NS3-10 | 4.3, 4.6 |
| H9 | Coalition-wide labels give bhyve and image tools the roles | A role only for the unit's launched main process by audit token, with FSB's launch-token binding (bound at pdfork, execgen latch); `OpenPortData` bound to `(instance_uuid, plug_gen)`; OS3 launches bhyve with no fabric route; Q6 rewritten | 7.5, 7.6, 7.9, 8, 15 |
| M1 | Gate list misses privileges of handed-out rights; mac_capability already has priv hooks | List derived from the handed-out rights table; extend `sys_mac_priv_grant`; 1.1 corrected; pin per right set | 1, 7.4 |
| M2 | `NOPRIVS` is per process; gate privileges travel with descriptors | Invariant restated; `NetworkStack` gets `VNR_IFCREATE_BASIC` (cloner allowlist) and no `VNR_SYSCTL`; Q14 | 2.3, 7.4, 7.6, 11, 15 |
| M3 | `ifnet_derive_at` breaks invariant 1 | Target must be the source credential's prison or a descendant (`EXDEV`) | 3 |
| M4 | Ancestor removal; netonly parameters are consulted | Both removal paths converge; effective parameter table; pins | 2.1 |
| M5 | pf unit exhaustion | Fabric opens, binds, commits, closes per transaction; per-label cap on `OpenStackPf`; unit budget stated | 5.3, 7.5, 7.7 |
| M6 | `request_id` journal replays stale answers | Journal keyed on (label, client uniqueid from the stamp, `request_id`), bounded per instance | 7.6 |
| M7 | Blocking closes in main; head-of-line blocking | Main never closes kept descriptors (fabric worker destroys them on a pool); bounded thread pool with per-object ordering | 7.3, 7.8 |
| M8 | Announce: REVARP policy, allowed-pair MACs | `VIRTIO_NET_F_GUEST_ANNOUNCE` first, host RARP fallback; port policy passes REVARP from the port MAC; pins | 8.4, 13 |
| M9 | OpenStack does not need `cr_netprison` | NS1 is stacks with whole-credential re-home; model A (`cr_netprison`, `vnet_enter`, audit, no-new-privs) is slice NS6, later; NS2-NS5, NB, OS depend on NS1 only | 2, 9, 13 |
| M10 | No DHCP/metadata | Q13 | 15 |
| M11 | Any VLAN tag on the physnet | Kernel-held tag range on the delivered descriptor (`IFNIOC_LIMIT_VLAN`, SB1 `vlan_range`), checked in `ifnet_create_child` and `vlan_parent_p`; residual stated exactly | 3.6, 7.4, 14 |
| L1 | `DIOCUDPSTATECOND` unclassified | `PFS_STATES` | 5.2 |
| L2 | Write upgrade must reach `pf_eth_ioctl`; quota path has no `FWRITE` check | Stated | 5.1 |
| L3 | "Above securelevel 1 only reads pass" inaccurate | Corrected | 5.4 |
| L4 | NB1-2 proves nothing | `jail_socket(S, AF_INET, SOCK_RAW)` expects `EPERM`; NB1-1 restated | 13 |
| L5 | Locking details | `sx_slock` for derive-at; sx taken in `if_desc.c` around hook calls; name-path wrappers take it | 3, 4.3 |
| L6 | `vnet_enter` checks outside `allprison_lock` | All under the shared lock | 9.2 |
| L7 | Rule item 7 lists one-source calls | Corrected | 2.6 |
| L8 | Pre-minted data descriptor sets `tun_pid`; `TD_TO_VNET` in the KPI | Minted on demand per `OpenPortData`; KPI uses `ifp->if_vnet` | 6.1, 7.7 |
| L9 | `tapfd:` matches the `tap` prefix | A distinct backend entry; pin with `-R` | 6.3 |
| L10 | T0 and NRIP save; single-host step | T0 records whether `nrip-save` is dropped; single-host intermediate gate | 10 |
| L11 | Citation precision | `:1267` named, ARP line covers REVARP | 1, 6.1 |

## 0. Summary

Two models give a process its own network (book ch-19). **Model B,
borrowed sockets** (`jail_socket(2)`), exists. **Model A, a process in its
own stack** today needs a full vnet jail, which changes far more than the
network.

**The stack handle (slice NS1).** A **network-only prison** (`PR_NETONLY`) is
a process-less child prison that exists only to own a vnet. A **vnet
descriptor** (`DTYPE_VNET`) is the handle on a stack: owning (its last close
removes the prison) or derived from a jail descriptor of a full vnet jail;
object rights `VNR_*`, fixed at mint, only shrinking. A descriptor minted into
a stack carries the minting credential **re-homed whole** into that stack's
prison, the owner's `jail_socket` Q2 rule (rev 1.1, M9). On it:

| Level | Mechanism | Section |
|---|---|---|
| Stack | `vnet_create(2)`, `vnet_open(2)`, `VNIOC_INFO/LIMIT/SYSCTL` | 2 |
| Sockets in the stack | `jail_socket(2)` with a vnet descriptor | 2.5 |
| Interfaces in the stack | `ifnet_create_at(2)`, `ifnet_open_at(2)`, `ifnet_derive_at(2)` | 3 |
| Uplinks from a delivered parent | `ifnet_create_child(2)` with `IFNR_SPAWN` (vlan with a kernel-held tag range; epair joined to a bridge) | 3.6 |
| L2 membership and static MACs | `IFNIOC_BRIDGE_ADD/DEL/SADDR/DADDR`, `IFNIOC_VLAN_SET/CLEAR`, `IFNIOC_LAGG_ADD/DEL`: two descriptors, no names | 4 |
| pf of the stack | `DIOCBINDVNET`: a fresh `/dev/pf` descriptor bound to a vnet descriptor with an immutable command scope | 5 |
| VM ports | tap/tun **data descriptors**, descriptor-only taps, bhyve `tapfd:` | 6 |
| Routing of one table | `SO_RTLOCK` (`vnet-and-fib-descriptors.md` 3, unchanged) | - |

**Model A (slice NS6, later).** A **network prison** on the credential
(`cr_netprison`) and `vnet_enter(2)` put a process in a network-only stack
without changing its jail. An enter by a credential without `PRIV_NET_VNET`
sets no-new-privileges, so set-id programs cannot be steered onto a network
the enterer controls (H6). The `cr_prison` audit is complete (H5). The
OpenStack path does not depend on NS6 (M9).

**The OpenStack network fabric** is two new endpoints of BSDNetwork
(`system.Network.Fabric`, `system.Network.Stack`) and one new method of
`system.Network.PF`. They reuse BSDNetwork's admission limits, label policy,
audit and capbundle declaration. One **fabric worker**, forked before
`NOPRIVS`, holds the new gate `SYS_GATE_NETWORK`, which grants through the
existing `sys_mac_priv_grant` exactly the privileges of the rights the fabric
hands out. A fabric role is granted only to a configured unit's **launched
main process**, identified by its audit token with FSB's launch-token binding
(H9). Each tenant network is a network-only stack with a bridge, its uplink
and the VM taps; tap members do not learn, carry static MAC entries, and are
filtered on input before learning (H1); the bridge filters VLANs, with every
member untagged-only (N7). A port is never a bridge member
before its policy is committed.

## 1. What holds on dev (`acd963c3153`)

| Item | Where | Note |
|---|---|---|
| Stack selection | `CRED_TO_VNET(cr) (cr)->cr_prison->pr_vnet`, `TD_TO_VNET`, `P_TO_VNET` (`sys/net/vnet.h:247-249`) [R] | |
| vnet ownership | `vnet_alloc()` only in jail creation (`kern_jail.c:1950-1952`), `vnet_destroy()` only at the prison's last reference (`:4103-4104`) [R] | |
| Free credential slot | `void *cr_pspare2[1]` in the copy region (`sys/sys/ucred.h:95`); `crcopy` holds `cr_prison` (`kern_prot.c:3099`), `crfree` frees it (`:3069-3070`) [R] | used by NS6 only |
| Jail creation | `kern_jail_set_common` (`kern_jail.c:1055`), `children.max` (`:1106`, `:1202`), `JAIL_AT_DESC` (`:1105-1111`), `JAIL_OWN_DESC` (`:1171-1210`), a new jail copies root, securelevel, `allow`, devfs ruleset from the parent (`:1895-1941`) [R] | |
| Removal | owning jail descriptor close removes the jail (`kern_jaildesc.c:292-302`), `JDF_REMOVED`/`NOTE_JAIL_REMOVE` (`:254`, `:366`); removing a jail removes its descendants (`prison_deref_kill`, `FOREACH_PRISON_DESCENDANT`, `kern_jail.c:4151` on) [R] | |
| Privilege | `priv_check_cred`: `mac_priv_check` first (`kern_priv.c:174`), `prison_priv_check` denial is final for a jailed credential, `mac_priv_grant` last (`:128`) [R] | |
| mac_capability priv hooks | `sys_mac_priv_check`, `sys_mac_priv_grant` (`mac_capability_system.c:1807`, `:1884`, registered `:1906-1907`; the grant serves `PRIV_FIRMWARE_LOAD` through `SYS_GATE_KLDLOAD`); capprotect's `mpo_priv_check` [R] | rev 1.0 said none; corrected (M1) |
| Self restriction | `CP_SF_NOPRIVS`: every `priv_check` `EPERM`, keyed to `curthread->td_proc` (`mac_capability_capprotect.c:1015-1034`) [R]; **not inherited by fork** (only `CP_SF_PTRACE` is, `:637-678`) [R]; never applies to checks made in a kernel thread (netlink taskqueue `netlink_domain.c:409-413`, aiod) [R] | per process, not per credential (M2). Rev 1.4: GP2 (`global-privileges-slices.md`) adds `CRED_FLAG_NOPRIVS`, inherited by fork and exec, and netlink sender capture; this design assumes GP2 |
| System gates | `SYS_GATE_*` 0x0001-0x1000 (`mac_capability_system_proto.h:88-105`, `SYS_GATE_ALL` 0x1ffb); `sys_holds_gate(cred, gate, name)` keyed by `cr_imageid` (`mac_capability_system.c:486-520`); declared by `capabilities { system = [...]; }` (BSDNamespace) [R] | |
| sysctl in capability mode | `sysctl_root`: `ECAPMODE` without `CTLFLAG_CAPRD/CAPWR` unless `SCTL_GATED` (`kern_sysctl.c:2384`); `CTLFLAG_SECURE` (`:2394-2399`); write privilege, `PRIV_SYSCTL_WRITEJAIL` for a vnet-owning `cr_prison` (`:2410-2422`); MAC hook (`:2440`); `SCTL_GATED` 2 (`sysctl.h:165`) [R] | |
| `jail_socket(2)` | `jail_socket_check_jail`, `kern_jail_socket` (`uipc_syscalls.c:289-420`), re-home `cr_prison` (`:388-391`) [R] | syscall 1038 |
| Interface descriptors | `sys/net/if_desc.c`: `ifdesc_mint_check` (`:186-206`), `ifdesc_vjail` (`:685`, `:698`), `ifdesc_vmove` (`:721`), `ifdesc_vreclaim` (`:764`), `ifdesc_ioctl` (`:799`), `ifdesc_install` (`:965`), `sys_ifnet_open` (`:1010`), `sys_ifnet_create` (`:1070`), `sys_ifnet_derive` (`:1145`); `if_desc.h:54-99` [R] | `ifnet_create` is `STD`, `ECAPMODE` |
| Bridge | `BRIDGE_LOCK` is an sx (`if_bridge.c:250`); `PRIV_NET_BRIDGE` for `BC_F_SUSER` (`:1035-1036`); `bridge_clone_destroy` (`:904`) purges members under `BRIDGE_LOCK` without the detach sx, then `ether_ifdetach`; `bridge_ioctl_add` (`:1320-1525`, `ifunit` `:1326`); `bridge_ioctl_del` (`:1528-1540`); static entries `bridge_ioctl_saddr`/`daddr` by name (`:1768`, `:1809`); `bridge_input` (`:2800`) learns (`bridge_rtupdate`, `:2980`) before any pfil; `bridge_forward` (`:2649`, learning `:2677`); `bridge_pfil`: ARP and REVARP `return (0)` (`:3966-3968`), non-IP passes with `pfil_onlyip == 0` (`:3971-3984`), link-layer pfil only for `PFIL_OUT` with `pfil_layer2` (`:3989-3998`); per-vnet `pfil_member` (`:486-489`), `pfil_onlyip` default 1 (`:472-475`) [R] | owner draft in this file (OC-1) |
| Link-layer input pfil | `ether_demux` (`if_ethersubr.c:822`), never reached by a bridged frame (`BRIDGE_INPUT`, `:621-623`); pf_ether hooks on `V_link_pfil_head` in and out (`pf_ether.c:1375-1388`) [R] | |
| VLAN | `SIOCSETVLAN`: home-vnet rule (`if_vlan.c:2308`), parent by name (`:2320`), `vlan_config` (`:1646`); `vlan_unconfig` (`:1827`); `vlan_clone_destroy` (`:1367`) [R] | |
| lagg | `SIOCSLAGGPORT`/`DELPORT` (`if_lagg.c:1615-1700`), `lagg_port_create` (`:738`), `lagg_clone_destroy` (`:625`) [R] | |
| tap | clone creates the cdev (`tun_clone_create`, `if_tuntap.c:545-590`); `tunopen` exclusive (`:1259-1263`), **takes `tun_busy_locked()` for the whole open** (`:1267`), sets `TUN_OPEN` (`:1283`), `devfs_set_cdevpriv` (`:1295`); `tun_destroy` sets `TUN_DYING` and waits for `tun_busy == 0` (`:679-690`) [R] | H2 |
| bhyve | tap backend opens `/dev/<name>` (`net_backends.c:164`), limits (`:139-207`), backends matched by name prefix (`:613`) [R]; migration `-R fd` and `migrate fd=` (`bhyve.8:490-512`, `:600-629`); no guest announce in `pci_virtio_net.c` [R] | |
| pf | `pf_fbsd_open` (`pf_freebsd.c:1350-1400`), 1023 global units (`PF_FBSD_UNITS`, `:1308`); `DIOCBINDJAIL` (`:1405-1446`); `pf_fbsd_use` (`:1450`); securelevel (`:1631-1633`); quota path for `DIOCSETLIMIT` in a non-default vnet; `DIOCADDQUEUE` `EOPNOTSUPP`; ether ioctls to `pf_eth_ioctl(cmd, data, flags, ...)` [R]; securelevel table `pf_ioctl.c:2230-2287`; `struct pf_rule_jail` (`pfvar.h:367`, `:695`); `DIOCBINDJAIL _IOW('D', 235, int)` (`:1947`) [R] | |
| BSDNetwork | see 7.1 | |
| Numbers | last syscall 1040 `rdom_join`; last audit event 43992; last `DTYPE` 139; last `KF_TYPE` 135; free Capsicum bits `CAP_UNUSED1_26`..`_44`, `CAP_ALL1 0x01FFF00001FFFFFF` [R] | recheck at implementation |

Prerequisites on dev: **ID3** (capability-mode refusal of name-addressed
interface ioctls; 7.4 relies on it) and the **FSB slice that lands G-1**
(launch token fields with `launch_jid`, `svc_launch_token_image()`) and
**F-1.2** (`channel_message_audit_token`) (7.5 relies on them; rev 1.2 N9).

## 2. Network-only prisons and the vnet descriptor (slice NS1)

### 2.1 Network-only prison (`PR_NETONLY`)

A child prison created with a new vnet and marked `PR_NETONLY` (internal
flag in `jail.h` beside `PR_REMOVE`; read-only jail parameter `netonly`).

- **Created only by `vnet_create(2)`**, never by `jail_set(2)` (`netonly`
  not settable: `EINVAL`). Parent: the caller's prison or the jail a jail
  descriptor names (`JAIL_AT_DESC` precedent). Name: its jid. `children.max` 0.
- **Refused:** `jail_attach(2)`/`jail_attach_jd(2)` into it (`EINVAL`),
  `jail_set(2)` updates (`EPERM`), `jail_remove(2)` naming it (`EPERM`),
  children. `jail_get(2)`/`jls` show `vnet` and `netonly`.
- **Removal (M4).** Two paths, which converge: the owning vnet descriptor's
  last close runs `prison_remove()`; removing an ancestor removes it with
  every descendant (`prison_deref_kill`, `kern_jail.c:4151` on). The owning
  close tolerates an already-dying prison (does nothing more), as
  `jaildesc_close` does (`kern_jaildesc.c:292-302`). Either way the prison
  stays dying while any credential holds it, and its vnet and the interfaces
  loaned into it live until the last reference (owner's Q7/Q8 class).
  Removal raises the vnet descriptor's hang-up (2.3).
- **Effective parameters (M4).** Copied from the parent at creation like any
  jail and **consulted** where a credential re-homed into it is checked:

  | Parameter | Value | Read by |
  |---|---|---|
  | `allow.*` | `JAIL_DEFAULT_ALLOW & ppr->pr_allow` at creation; raising a bit in the parent never reaches it, clearing one does | `prison_allow()` callers. Not `prison_check_af()`: it returns 0 for a prison that owns its vnet, so `allow.socket_af` never restricts a socket in a stack |
  | ip4/ip6 | none (vnet owner) | address checks: unrestricted in its stack |
  | securelevel | parent's, following the parent's raises | pf (5.4), `CTLFLAG_SECURE` (2.4) |
  | root, devfs ruleset, osrelease | parent's | nothing a re-homed socket or descriptor reaches [I], pinned by NS1-14 |
  | host information (hostname, domainname, UUID, hostid) | its own: a prison with a new vnet is PR_HOST; the hostname is empty | ICMPv6 node information for the stack's addresses (`icmp6.c:694` finds the prison that owns the stack), so it answers with an empty name |

### 2.2 Credentials of stack objects

Every descriptor or socket minted into a stack takes
`cred_stack(src, pr)`: `crdup(src)`, then `prison_free(cr_prison)`,
`prison_hold(pr)`, `cr_prison = pr`. This is the composition
`kern_jail_socket` already uses (`uipc_syscalls.c:388-391`) and the owner's
Q2 rule, for full vnet jails and network-only prisons alike (M9). A
credential so re-homed is jailed in a `PR_VNET` prison: network privileges
pass `prison_priv_check`'s `PR_VNET` list (`kern_jail.c:4884`) and are then
granted by the credential's own uid or by a MAC grant (7.4); everything else
is denied as in a vnet jail.

**Owner and ancestry (M3, rev 1.2 N1).** New `prison_owner(pr)` in
`kern_jail.c`: the nearest ancestor-or-self of `pr` that is not
`PR_NETONLY` (a network-only prison has no children, so this is `pr` or its
parent). A network-only prison is transparent for the jail tree: the target
prison of any cross-stack mint must lie in the subtree of
`prison_owner(<source credential>->cr_prison)` (`EXDEV`), and in the subtree
of the caller's prison (`EPERM`, the `jail_socket` rule). So a credential
jailed in the quarantine stack Q may be re-homed into S, a network-only
sibling with the same owner, but never into another owner's stacks or above
the owner. A credential is never moved across owners or up. "Subtree" here
**includes the owner itself** (rev 1.3, P5): re-homing into the owner needs a
vnet or jail descriptor of the owner, which is authority over it already
(prison0 has none); the move test of 3.5 still excludes the descriptor's own
prison as a target.

**Descriptor-minted mark (N8, rev 1.3 P2).** A new `cr_flags` bit
`CRED_FLAG_DESCMINT`, value **0x00000010** (rev 1.5), means "privilege was checked at mint, with the minter's
restrictions in force". Bit values (rev 1.5, settled with the GP2
implementer):
- `CRED_FLAG_NOPRIVS` (GP2) is `0x00000008`;
- `CRED_FLAG_DESCMINT` is `0x00000010`. NS1 (`kern/netstack-ns1`
  f4260f55da1) currently uses `0x8` and moves to `0x10` at its rebase onto
  GP2.

Rules:
1. The interface and vnet mints (`ifdesc_install`, `ifnet_create`,
   `ifnet_open`, the `_at` calls, `ifnet_create_child`, `vnet_create`,
   `vnet_open`) store a `crdup()` (for cross-stack mints, `cred_stack()`) of
   the minting credential instead of `falloc`'s shared reference, run every
   mint privilege check on it **with the bit clear**, so capprotect's
   `NOPRIVS` (keyed to the calling process) applies, and set the bit only
   after all checks passed. **Rev 1.7 (R3-M1): "every" includes the system
   call's own checks**, which ID2 and rev 1.6 made on `td`:
   - `PRIV_NET_IFCREATE` and, for an owning descriptor, `PRIV_NET_IFDESTROY`
     in `sys_ifnet_create` (`if_desc.c:1090-1094`), `ifnet_create_at` and
     `ifnet_create_child`;
   - `PRIV_NET_VNET` in `vnet_create`.

   The mint makes its copy at entry (`mintcred = crdup(td->td_ucred)`),
   registers it as `td_gateop_cred` (GP4-OC-1) for the whole system call,
   and makes each check on it **at the same errno position as before**. A
   cross-stack mint re-homes that same copy in place (the `cred_stack`
   composition: `prison_free`, `prison_hold`, `cr_prison = pr`) once the
   target prison is known. The re-homed copy becomes `f_cred`. On failure
   the copy is freed.
2. The bit is never set when the minting process has `NOPRIVS`. A new
   capprotect query, `capprotect_noprivs(td)`, is consulted at that point.
   Rev 1.5 (H1): it is true when the calling process is shielded with
   `CP_SF_NOPRIVS` **or** `td->td_realucred` carries `CRED_FLAG_NOPRIVS`
   (GP2). It tests the thread's counted process credential, never `td_ucred`,
   which the ifdesc swap and `sys_capmode_suspend` replace.
   With GP2 a fork child of a `NOPRIVS` process carries the flag, so it
   cannot mark mints by forking first. Such a mint still succeeds where its
   checks pass (a `NOPRIVS` process whose mint needs no privilege), but its
   credential stays unmarked. Because the stored copy is a `crdup` of the
   minting credential, it also carries `CRED_FLAG_NOPRIVS`, and every later
   check on it is refused.
3. `jail_socket(2)` socket credentials are never marked: they are the
   holder's own credential re-homed, like `socket(2)`'s. `kern_jail_socket`
   asserts it (`KASSERT`, rev 1.4).
4. `crcopy()` clears the bit unconditionally (`kern_prot.c:3095` assigns
   `cr_flags` from the source in one statement; it becomes
   `src->cr_flags & ~CRED_FLAG_DESCMINT`), so no copy ever inherits it.
   **`cred_stack()` never sets the bit** (rev 1.4, GA4; this corrects rev
   1.3's "`cred_stack()` and the mints set it"). Only the mint callers set
   it, on their own `crdup` or `cred_stack()` result, after rule 1.
   `CRED_FLAG_NOPRIVS` is the opposite case: `crcopy()` keeps it (GP2).
5. `KASSERT((cr->cr_flags & CRED_FLAG_DESCMINT) == 0)` in `proc_set_cred()`
   and `cred_update_thread()`: no process or thread credential carries it.
6. **An `IFNR_DRIVER` mint is never marked** (rev 1.4, GA1/C3). Driver
   requests check whatever privileges each driver chooses, for example
   `PRIV_DRIVER` before ixl's NVM access (`if_ixl.c:1983-1990`). These are
   device-wide, not network-object, privileges. A credential minted with
   `IFNR_DRIVER` in its rights stays unmarked. A descriptor derived from it
   without `IFNR_DRIVER` keeps the source's unmarked credential (`ifnet_derive`
   keeps `f_cred`). **Owner: NS1**, which converts the existing
   `ifdesc_install` mints to rule 1 and so decides when the bit is set. NS1 records
   such a mint in a new `ifd_flags` bit `IFDF_DRIVERMINT`. CP1 asserts, where
   `ifdesc_ioctl` enters a descriptor operation, that a marked `f_cred` never
   belongs to a descriptor with `IFDF_DRIVERMINT`.

The mark alone exempts nothing. What it exempts, and when, is CP1's
narrowed rule (13, CP1: C1 allowlist, C2 thread scope). Used only by CP1
(Q14).

### 2.3 The vnet descriptor (`DTYPE_VNET`)

```c
struct vnetdesc {
	struct prison	*vd_pr;		/* prison_hold */
	uint64_t	vd_rights;	/* VNR_*; only shrinks */
	uint32_t	vd_flags;	/* VNET_F_OWNING, VNET_F_HUP */
	struct selinfo	vd_sel;
};
```

- `DTYPE_VNET` **140**, `KF_TYPE_VNET` **136**, procstat type `V`.
  `fp->f_cred` is `cred_stack(td->td_ucred, pr)`: the credential every
  operation runs with and the one privileges were checked against.
- fileops: `ioctl` (`'O'` group, numbers from 32; `'V'` is `VMIO_*`,
  `if_tap.h:74-76`), `poll`/`kqfilter` (`POLLHUP`, `EVFILT_READ`+`EV_EOF` at
  removal, from `jaildesc_knote`'s removal point), `stat`, `fill_kinfo` (jid
  when the prison is the reader's or a descendant, else 0; `KF_VNET_NETONLY`,
  `KF_VNET_OWNING`, `KF_VNET_HUP`), `close`, `cmp`. Passable.
- Capsicum gate: `fget(td, fd, CAP_IOCTL)` on every vnet-descriptor call, as
  `ifnet_derive(2)`; object rights decide the rest.

Rights (fail closed; mint privilege checked with `priv_check_cred(fp->f_cred,
...)`):

| Right | Bit | Allows | Mint privilege |
|---|---|---|---|
| `VNR_INFO` | 0x001 | `VNIOC_INFO`, `VNIOC_SYSCTL` reads | none |
| `VNR_ENTER` | 0x002 | `vnet_enter(2)` (NS6) | none (NS6's no-new-privs rule) |
| `VNR_SOCKET` | 0x004 | `jail_socket(2)` with this descriptor | none |
| `VNR_IFCREATE` | 0x008 | `ifnet_create_at(2)`, any cloner | `PRIV_NET_IFCREATE`; rev 1.8: also `PRIV_NET_IFDESTROY`, `PRIV_NET_SETIFFLAGS`, `PRIV_NET_SETIFMTU`, `PRIV_NET_SETIFCAP` (the 3.6 child-allowlist privileges), so mints through it (grant form (iii), 7.4) can be owning and carry `INFO|FLAGS|MTU|JOIN|DERIVE|DESTROY` |
| `VNR_IFCREATE_BASIC` | 0x400 | `ifnet_create_at(2)` for `epair`, `bridge`, `lo` only (M2) | as `VNR_IFCREATE` (rev 1.8) |
| `VNR_IFOPEN` | 0x010 | `ifnet_open_at(2)` | none (interface rights checked at that mint) |
| `VNR_IFMINT` | 0x020 | target of `ifnet_derive_at(2)` | none |
| `VNR_IFMOVE` | 0x040 | argument of `IFNIOC_VMOVE`/`IFNIOC_VRECLAIM` | `PRIV_NET_SETIFVNET` |
| `VNR_PF` | 0x080 | target of `DIOCBINDVNET` (5) | `PRIV_NET_VNET` (new) |
| `VNR_SYSCTL` | 0x100 | `VNIOC_SYSCTL` writes | `PRIV_NET_VNET` |
| `VNR_DERIVE` | 0x200 | source of `vnet_open(2)` | none |

`PRIV_NET_VNET` is new in the 5BSD block of `priv.h` and in the `PR_VNET`
list of `prison_priv_check_impl`.

System calls (proposed numbers, rechecked at implementation):

```c
int vnet_create(int jfd, uint64_t rights, int flags);	/* 1041, AUE_VNET_CREATE 43993 */
int vnet_open(int fd, uint64_t rights, int flags);	/* 1042, AUE_VNET_OPEN 43994 */
	/* flags: VNET_F_CLOEXEC, VNET_F_CLOFORK; vnet_create is always owning */
```

Both `STD|CAPENABLED`.

**`vnet_create(jfd, rights, flags)`**: `EINVAL` (rights, flags); `jfd == -1`:
parent is the caller's prison; else `fget(jfd, CAP_JAIL_SET)` and
`jaildesc_get_prison()` on that held file, a `PR_NETONLY` parent `EINVAL`
(explicit, not through `children.max`; rev 1.3 P5), `priv_check_cred(jfp->f_cred,
PRIV_JAIL_SET)` (`EPERM`), parent the caller's prison or a descendant
(`EPERM`) and alive (`ENOENT`); `PRIV_NET_VNET` on the mint copy
`mintcred = crdup(td->td_ucred)`, registered as `td_gateop_cred` from here
to the end of the call (`EPERM`; rev 1.7, R3-M1: not on `td`);
creation through `kern_jail_set_common`'s creation path with the fixed
parameters of 2.1 as a kernel-built option list, under the existing limits
(`EAGAIN`) and the dq CHILD record; the same copy re-homed into `pr` (the
`cred_stack` composition) becomes `fp->f_cred`; per-right privilege against
it (`EPERM`, prison removed); install with
`VNET_F_OWNING` (a jail descriptor source follows the derived-descriptor
rule as a different-type source). A failed install removes the prison.

**`vnet_open(fd, rights, flags)`**: from a jail descriptor of a full vnet jail
(`CAP_JAIL_VNET`, the former `CAP_UNUSED1_44`; alive `ENOENT`, `PR_VNET`
`EINVAL`, the caller's prison or a descendant `EPERM`,
`priv_check_cred(jfp->f_cred, PRIV_JAIL_ATTACH)`, `mac_prison_check_attach`,
`dqres_jail_socket_check` under `allprison_lock`; credential
`cred_stack(td->td_ucred, pr)`), or from a vnet descriptor (`VNR_DERIVE`,
rights a subset, `crhold(srcfp->f_cred)`). Never owning; installed by the
derived-descriptor rule.

### 2.4 `VNIOC_INFO`, `VNIOC_LIMIT`, `VNIOC_SYSCTL` (H4)

- `VNIOC_INFO` `_IOR('O', 32, struct vnet_info)`: flags (`VNI_F_NETONLY`,
  `VNI_F_OWNING`, `VNI_F_DYING`), the jid of the prison that owns the stack
  (the global jid, as `jls(8)` shows it on the host; not relative to the
  caller's jail), rights. `VNIOC_LIMIT` `_IOW('O', 33,
  uint64_t)`: narrows.
- `VNIOC_SYSCTL` `_IOWR('O', 34, struct vnet_sysctl)` (OID array,
  `namelen`, old and new buffers). Rev 1.2 (N6): `sysctl_root` has no
  `CURVNET_SET`; `userland_sysctl` does (`kern_sysctl.c:2603`,
  `CURVNET_SET(TD_TO_VNET(td))`). So the ioctl does not call
  `userland_sysctl`: it builds its own `struct sysctl_req` (old and new user
  buffers as `userland_sysctl` sets them up, wiring included) with a new
  in-kernel flag **`SCTL_VNETDESC`** (4; free beside `SCTL_GATED` 2 at
  `sysctl.h:165`; set only here, never from userland) and a new field
  `req->cred` (the descriptor's `f_cred`), and calls `sysctl_root` inside
  `CURVNET_SET(pr->pr_vnet)` ... `CURVNET_RESTORE()`. With the flag,
  `sysctl_root`:
  1. right after `sysctl_find_oid`, refuses an OID without `CTLFLAG_VNET`
     (`EPERM`), before any other test;
  2. skips the capability-mode test (`kern_sysctl.c:2384`) and the write
     privilege test (`:2410-2422`): the authority is `VNR_SYSCTL` (write) or
     `VNR_INFO` (read), checked by the ioctl;
  3. checks `CTLFLAG_SECURE` against `req->cred` if set, else
     `req->td->td_ucred` (rev 1.5, review M7), so the stack's prison's
     securelevel binds on writes;
  4. runs the MAC hook with the same credential (`req->cred` if set, else
     `req->td->td_ucred`; `:2440`). **Rev 1.5 (review M6):**
     `sys_mac_system_check_sysctl` sees `req`. For an `SCTL_VNETDESC` request
     it applies **only the isolate-set test** (a claimed OID stays refused
     to a foreign image) and **skips the capability-mode tail**
     (`mac_capability_system.c:585-590`, `:641-645`). The request is
     `CTLFLAG_VNET` only and already authorized by `VNR_SYSCTL`/`VNR_INFO`.
     Without this, a capability-mode minter such as the fabric worker
     (`vnet_create` with `VNR_SYSCTL`) would make every write `EPERM`.
     Pinned by NS1-7b. **Order (rev 1.6, R2-L7):** for an `SCTL_VNETDESC`
     request this branch applies before GP2 item 8a's `NOPRIVS` clause,
     because the descriptor is the authority and no privilege check runs. A
     `NOPRIVS` holder of a `VNR_SYSCTL` descriptor can write.
  5. sets `req->cred` only when the request writes, that is, only under
     `VNR_SYSCTL`; a `VNR_INFO`-only read leaves it NULL (rev 1.4, GA4).
     **Rev 1.6 (R2-M5; replaces rev 1.5's numeric deny table):** right
     after `sysctl_find_oid`, `VNIOC_SYSCTL` admits a leaf only if:
     - its `oid_handler` is one of the standard value handlers
       (`sysctl_handle_bool`, `_8`, `_16`, `_32`, `_int`, `_long`, `_64`,
       `_string`, `_opaque`, and their unsigned forms); or
     - it carries a new explicit opt-in flag, `CTLFLAG_VNETDESC`. The
       implementer confirms a free `CTLFLAG` bit; if none is free, use an
       OID-pointer allowlist that a handler's owner fills at registration
       with `sysctl_vnetdesc_allow(oid)`.

     Everything else is `EPERM`, for reads and writes. This is fail-closed
     for modules loaded later and handlers changed by syncs. Custom handlers
     are opted in one by one, after review that they decide no authority
     from `req->td` and touch only per-vnet state. `net.bpf.stats`
     (`bpf.c:239-241`, custom handler `:2780`) is refused by default: it
     lists the pids and commands of the stack's bpf users, and a vnet-jailed
     root of another jail would otherwise read processes `p_cansee` hides.
     Pinned by NS1-7c.
  `sysctl_root` switches with `CURVNET_SET`/`CURVNET_RESTORE`, never a bare
  `curvnet` assignment. The owner's draft assigns `curvnet` directly, and
  NS1 corrects that.
  No `td_ucred` swap. **Rule for handlers (N6):** a handler still sees
  `req->td`, the caller's thread (its capability mode and uid). A
  `CTLFLAG_VNET` handler must not decide write authority from `req->td`
  (`priv_check(req->td, ...)`, `req->td->td_ucred`). Rev 1.4 correction:
  `net.bpf.stats` **is** `CTLFLAG_VNET` (`bpf.c:239-241`); `rss_config.c:526`
  must be checked. `net.bpf.stats`, its zeroing write included, is refused
  by rule 5 (rev 1.5; review L12). Rev 1.6: custom handlers are refused by default (rule 5 allowlist). NS1 greps every `CTLFLAG_VNET` handler
  for `req->td` uses and for privilege checks. Each handler that checks a
  privilege stays refused (not opted in). A handler that uses
  `req->td` for something other than authority is fixed to use `req->cred`
  when set. It also lists every `CTLFLAG_VNET` handler that writes non-`V_`
  (global) state; such OIDs are never opted in. Appending `cred` to `struct sysctl_req` is a KBI
  change: an UPDATING entry and a module rebuild note. A `CTLFLAG_VNET` OID's
  storage is the stack's own, what a vnet jail's root may already write in
  its jail.

### 2.5 `jail_socket(2)` with a vnet descriptor

`kern_jail_socket` accepts a vnet descriptor in `jfd`: `fget` with
`CAP_IOCTL`, `VNR_SOCKET` (`ENOTCAPABLE`); the vnet descriptor's right
replaces the `PRIV_JAIL_ATTACH` test on the jail descriptor's minter; the
credential is `cred_stack(td->td_ucred, pr)` as today. The descendant rule
(`uipc_syscalls.c:304-305`) for a vnet-descriptor source tests the subtree of
`prison_owner(td->td_ucred->cr_prison)` (N1; a process credential is never
in a network-only prison, so this equals today's test for every process, and
the rule stays one function). Every other step is unchanged.

### 2.6 Derived-descriptor rule, items 7-8 (shared)

7. **Two sources (L7).** A call naming two source entries installs no looser
   than either: Boundary states the tightest of the request's and both
   entries'; ceiling per item 2 for each source, intersected; Capsicum
   rights per item 3 for the same-type source only; both entries read with
   `fdprop_reopen_snapshot()`. The only two-source call is
   `ifnet_derive_at(2)` (interface and vnet descriptors). `ifnet_create_at`,
   `ifnet_open_at`, `ifnet_create_child` and `vnet_create` with a jail
   descriptor have one source entry and follow items 1-6.
8. **Cross-stack credential.** A descriptor minted into another stack takes
   `cred_stack(<source credential>, target)` (2.2), not item 6's
   `crhold(srcfp->f_cred)`; every requested right is rechecked against it.

## 3. Target-stack mint (slice NS2)

```c
int ifnet_create_at(int vfd, const char *cloner, const void *params,
    size_t len, uint64_t rights, int flags);		/* 1043, AUE 43995 */
int ifnet_open_at(int vfd, const char *name, u_int index, uint64_t rights,
    int flags);						/* 1044, AUE 43996 */
int ifnet_derive_at(int fd, int vfd, uint64_t rights, int flags);
							/* 1045, AUE 43997 */
```

All `STD|CAPENABLED`. Common order: `EINVAL` (arguments, rights, flags;
`IFNR_DRIVER` in `rights` is `EINVAL`: it never crosses); `fget(vfd,
CAP_IOCTL)`, `EBADF`/`ENOTCAPABLE`/`EINVAL`; the vnet right
(`VNR_IFCREATE` or `VNR_IFCREATE_BASIC` with the cloner in its allowlist,
`VNR_IFOPEN`, `VNR_IFMINT`), `ENOTCAPABLE`; prison alive (`ENOENT`);
owner and ancestry of 2.2 (`EXDEV`, M3, N1: the subtree of
`prison_owner(<source>->cr_prison)`; for create and open the source
credential is the vnet descriptor's `f_cred`, already in the stack); `newcred =
cred_stack(<source credential>, pr)`; per-right privilege against `newcred`
(`ifdesc_mint_check`, `EPERM`). Rev 1.7 (R3-M1): `newcred` is registered as
`td_gateop_cred` for the whole call. `ifnet_create_at` and
`ifnet_create_child` make their `PRIV_NET_IFCREATE`/`PRIV_NET_IFDESTROY`
checks on it too (2.2 rule 1), never on `td`.

- **`ifnet_create_at`**: `sys_ifnet_create` with `CURVNET_SET(pr->pr_vnet)`
  around the cloner; `IFNET_F_OWNING` and `IFNET_F_NOPATHOPEN` (6.2) allowed.
- **`ifnet_open_at`**: `sys_ifnet_open` with the lookup under
  `CURVNET_SET(pr->pr_vnet)`.
- **`ifnet_derive_at`**: source `fget(fd, CAP_IOCTL)`, `DTYPE_IFNET`,
  `IFNR_DERIVE`, rights a subset, never owning. Under
  `sx_slock(&ifnet_detach_sxlock)` (L5: `if_vmove` and `if_detach` take it
  exclusive, so shared suffices): `!IFF_DYING` and `ifp->if_vnet ==
  pr->pr_vnet`, else `ENXIO`; the new descriptor is linked on `if_descs`
  (`ifdesc_link`) before the sx is dropped. Credential: the **interface
  minter's** re-homed (`cred_stack(srcfp->f_cred, pr)`), never the holder's. Rev 1.8: that copy is the mint copy registered as `td_gateop_cred`; a `GATEGRANT` source interface gives grant form (iii) (7.4).

Install by items 7-8 of 2.6.

### 3.5 Moves with a vnet descriptor

`IFNIOC_VMOVE`/`IFNIOC_VRECLAIM` (`if_desc.c:721`, `:764`) accept a vnet
descriptor as their argument; `VNR_IFMOVE` replaces `CAP_JAIL_IFMOVE` and
the jail descriptor minter's `PRIV_NET_SETIFVNET` test; the sx section is
unchanged. **Rev 1.2 (N1):** the descendant test in `ifdesc_vjail`
(`:698`, today `prison_ischild(fp->f_cred->cr_prison, pr)`) becomes "`pr` is
a strict descendant of `prison_owner(fp->f_cred->cr_prison)` and is not that
credential's own prison": for a descriptor homed in a full jail or prison0
nothing changes (the owner is its prison); for one homed in a network-only
stack (a fabric tap minted in Q) the target may be any other stack under the
same owner (S), but nothing outside the owner's subtree. The quarantine flow
then works: `IFNIOC_VMOVE(tap, S)` from the Q-homed owning descriptor,
`ifnet_derive_at(tap, S)`, and on unbind `IFNIOC_VRECLAIM(tap, S)` from the
Q-homed owning descriptor, which returns the tap to that descriptor's stack,
Q.

### 3.6 Parent-named creation: `IFNR_SPAWN` and `ifnet_create_child(2)` (H3, M11)

```c
int ifnet_create_child(int pfd, const char *cloner, const void *params,
    size_t len, uint64_t rights, int flags);		/* 1046, AUE 43998 */
#define	IFNR_SPAWN	0x0000000000010000ULL	/* on the parent */
#define	IFNIOC_LIMIT_VLAN	_IOW('O', 12, struct ifnet_vlan_range)	/* narrows only */
struct ifnet_vlan_range { uint16_t ivr_lo, ivr_hi; };	/* default 1-4094 */
```

`STD|CAPENABLED`. The parent descriptor names the stack and fixes the
relation; the caller chooses neither the stack nor the cloner freely:

| Parent type | `cloner` | Result |
|---|---|---|
| `IFT_ETHER`, `IFT_IEEE8023ADLAG`, `IFT_L2VLAN` | `"vlan"`, `params` = `{tag, proto}` | a vlan in the parent's stack with that parent, configured at creation (the `vlan_parent_p` body of 4.3); `tag` must lie in the parent descriptor's range (`EPERM`) |
| `IFT_BRIDGE` | `"epair"`, `params` NULL or a `uint32_t` of `IFNET_BRM_*` (4.2 allowlist; rev 1.3 P4) | an epair in the bridge's stack whose `a` half is added to the bridge (the `bridge_member_p` body, with those flags or the bridge's defaults); `b` by `ifnet_derive(PEER)` |
| anything else | - | `EINVAL` |

Order: `EINVAL` (arguments, rights, flags); `fget(pfd, CAP_IOCTL)`; not
`DTYPE_IFNET` `EINVAL`; `IFNR_SPAWN` `ENOTCAPABLE`; interface design 2.4 step 4
on the parent (its minter's stack, `ENXIO`); the table (`EINVAL`, `EPERM`);
`rights` within the **child allowlist** `IFNR_INFO | IFNR_FLAGS | IFNR_MTU
| IFNR_JOIN | IFNR_DERIVE | IFNR_VMOVE | IFNR_DESTROY` (`EINVAL` for anything
else, `IFNR_DRIVER`, `ADDR`, `ND6`, `HW`, `NAME`, `GROUP`, `LABEL`, `SPAWN`
included; rev 1.2 N2); the child's credential is a copy of the **caller's**
(`td->td_ucred`) bound to the parent interface's VNET prison, stored as a
`CRED_FLAG_DESCMINT` copy (2.2). This preserves the caller's uid and MAC
label while making descriptor operations execute in the child interface's
stack. The requested rights' mint privileges are checked against this copy
(`EPERM`), so for the fabric the gate list (7.4) is the bound. The parent's
`f_cred` (SwitchBoard's root credential for a delivered host interface) is
never lent: `IFNR_SPAWN` on the parent authorizes the creation and nothing
else. The parent's stack must be the caller's stack or one in the subtree of
`prison_owner(td->td_ucred->cr_prison)` (`EXDEV`).
Create in the parent's stack with `IFC_F_RETREF`, always owning, holding
`sx_slock(&ifnet_detach_sxlock)` around the configure (the hook body); **the
sx is dropped before any undo** (N10): on a failed configure or install the
new interface is destroyed after `sx_sunlock`, because `if_detach` takes the
sx exclusive and a shared-to-exclusive take on one thread deadlocks even with
`SX_RECURSE`. `IFNR_SPAWN`'s mint privileges (on the parent, checked when
SwitchBoard mints it): `PRIV_NET_IFCREATE`, `PRIV_NET_HWIOCTL`,
`PRIV_NET_BRIDGE`.

The tag range is per descriptor file (`ifd_vlan_lo/hi`), narrowed only by
`IFNIOC_LIMIT_VLAN`, copied by `ifnet_derive`, and checked by
`ifnet_create_child` and by `IFNIOC_VLAN_SET` (4.2) against the parent
descriptor. SwitchBoard sets it from the manifest before delivery (SB1).

Why this form: the host-stack authority stays per interface, delivered by
SwitchBoard with explicit rights and a kernel-held tag range; there is no
handle on the whole host stack. The rejected alternative, a delivered
host-stack vnet descriptor with a cloner allowlist, would let the fabric
create any listed cloner anywhere in the host stack and needs a second
allowlist mechanism.

## 4. Bridge, VLAN and lagg membership by descriptor (slice NS3)

### 4.1 Rights

| Right | Bit | On | Mint privileges |
|---|---|---|---|
| `IFNR_MEMBERS` | 0x2000 | the container (bridge, vlan, lagg): change members, parent, static entries | `PRIV_NET_BRIDGE`, `PRIV_NET_HWIOCTL`, `PRIV_NET_LAGG` |
| `IFNR_JOIN` | 0x4000 | the member: may become a member or a vlan parent (its MTU, capabilities and promiscuity may change) | `PRIV_NET_SETIFMTU`, `PRIV_NET_SETIFCAP`, `PRIV_NET_SETIFFLAGS` |

### 4.2 Requests (`'O'` group, on the container descriptor)

```c
struct ifnet_member_req {
	int		imr_fd;		/* member (or vlan parent) descriptor */
	uint32_t	imr_flags;	/* bridge add: IFNET_BRM_* */
	uint16_t	imr_tag;	/* vlan */
	uint16_t	imr_proto;	/* vlan: 0 = ETHERTYPE_VLAN */
	uint32_t	imr_spare[3];	/* zero */
};
struct ifnet_bridge_addr {
	int		iba_fd;		/* the member the entry points at */
	uint8_t		iba_addr[6];	/* unicast MAC */
	uint16_t	iba_vlan;	/* 0 or the bridge VLAN */
	uint32_t	iba_spare[2];	/* zero */
};
#define	IFNIOC_BRIDGE_ADD	_IOW('O', 6, struct ifnet_member_req)
#define	IFNIOC_BRIDGE_DEL	_IOW('O', 7, struct ifnet_member_req)
#define	IFNIOC_VLAN_SET		_IOW('O', 8, struct ifnet_member_req)
#define	IFNIOC_VLAN_CLEAR	_IO('O', 9)
#define	IFNIOC_LAGG_ADD		_IOW('O', 10, struct ifnet_member_req)
#define	IFNIOC_LAGG_DEL		_IOW('O', 11, struct ifnet_member_req)
#define	IFNIOC_BRIDGE_SADDR	_IOW('O', 13, struct ifnet_bridge_addr)	/* static entry (H1) */
#define	IFNIOC_BRIDGE_DADDR	_IOW('O', 14, struct ifnet_bridge_addr)
#define	IFNIOC_BRIDGE_VLANFILTER _IOW('O', 15, uint16_t)	/* N7: enable, default PVID */
```

**VLAN filtering (rev 1.2, N7).** `IFNIOC_BRIDGE_VLANFILTER(pvid)` on the
bridge (`IFNR_MEMBERS`) sets `IFBRF_VLANFILTER` and the bridge's default
PVID (`sc_defpvid`, which `bridge_ioctl_add` copies into each new member,
`if_bridge.c:1482`); allowed only while the bridge has no member (`EBUSY`),
and one-way (no request clears it). With it, `bridge_vfilter_in`
(`:3228` on) drops a frame whose tag is not in the member's set, and a
member with only a PVID and an empty tagged set (the default for a new
member) accepts untagged frames only: a VM's 802.1Q frame, whose tag
`ether_input` moved into `M_VLANTAG`, is dropped at the tap member, so it
never reaches a FLAT uplink with a VM-chosen VID. The descriptor path offers
no request that adds tagged VLANs to a member (`BRDGSIFVLANSET` stays a name
request); the fabric never needs one.

`IFNET_BRM_*` (bridge add flags, the bridge's `IFBIF_*` values,
allowlist): `LEARNING`, `DISCOVER`, `PRIVATE`; 0 keeps the bridge default
(`IFBIF_LEARNING | IFBIF_DISCOVER`, `if_bridge.c:1479`). A fabric tap member
is added with `DISCOVER` only, **without `LEARNING`** (H1).

`IFNIOC_BRIDGE_SADDR` installs an `IFBAF_STATIC` entry for `iba_addr`
pointing at the member `iba_fd` (the body of `bridge_ioctl_saddr`,
`:1768`, with the member given by pointer); `bridge_rtupdate` never moves a
static entry, so a forged source MAC cannot steal it. `DADDR` removes it
(`bridge_ioctl_daddr` body, `:1809`). Both need `IFNR_MEMBERS` on the bridge
and `IFNR_JOIN` on the member. A multicast or zero MAC is `EINVAL`.
**On a VLAN-filtering bridge (rev 1.3, P1)** lookups and learning are keyed
by `(mac, vlan)` with untagged frames tagged with the member's PVID by
`bridge_vfilter_in` (`bridge_input` re-reads the tag, `:2875-2881`), so an
entry at VLAN 0 would never match: with `IFBRF_VLANFILTER` set, `iba_vlan`
0 means the member's PVID, and a VLAN that is neither the member's PVID nor
in its tagged set is `EINVAL`.

Order for every request: interface design 2.4 steps 1-4 on the container;
container type matches (`ENOTTY`); flags and spare (`EINVAL`); member:
`fget(imr_fd, CAP_IOCTL)` (`EBADF`, `ENOTCAPABLE`), `DTYPE_IFNET` (`EINVAL`),
`IFNR_JOIN` (`ENOTCAPABLE`), both descriptors' stacks equal (`EXDEV`), member
in that stack and alive (`ENXIO`); for `IFNIOC_VLAN_SET` the tag in the parent
descriptor's range (`EPERM`, 3.6); then the helper (4.3) with its errnos in
the name path's order. Runs under the container's `f_cred`. `IFNIOC_VLAN_SET`
keeps the home-stack rule (`if_vlan.c:2308`, `EPERM`).

### 4.3 Pointer helpers, locks and container death (H8, L5)

Each driver exposes one pointer entry through a hook pointer, the
`bridge_input_p`/`vlan_trunk_cap_p` pattern:

```c
extern int (*bridge_member_p)(struct ifnet *br, struct ifnet *m, int op,
    uint32_t flags, const uint8_t *addr, uint16_t vlan);	/* ADD, DEL, SADDR, DADDR */
extern int (*vlan_parent_p)(struct ifnet *vlan, struct ifnet *parent,
    uint16_t tag, uint16_t proto);				/* parent NULL: clear */
extern int (*lagg_port_p)(struct ifnet *lagg, struct ifnet *port, int op);
```

A NULL hook is `ENXIO`. A failed request that must destroy something it
created (none of the membership requests do; `ifnet_create_child` does, 3.6)
destroys it only after `if_desc.c` has dropped the shared sx (rev 1.2, N10).

- **Locks (L5).** `if_desc.c` takes `sx_slock(&ifnet_detach_sxlock)`
  **around the hook call**, not module code, so no module text runs after
  the sx is dropped while the module unloads (unload destroys every clone,
  which needs the sx exclusive). The helper then takes the driver lock
  (`BRIDGE_LOCK`, `VLAN_XLOCK`, `LAGG_XLOCK`): the existing order is the sx,
  then the driver lock (the departure handlers run under the sx and take the
  driver lock). The name-path wrappers (`bridge_ioctl_add`, `SIOCSETVLAN`,
  `SIOCSLAGGPORT` after their name lookup) take the sx shared too and call the
  same body, which asserts it.
- **Member death and moves** are excluded for the whole operation by the
  shared sx (detach and vmove take it exclusive) plus an in-lock re-check:
  member not `IFF_DYING`, both `if_vnet` equal (`ENXIO`).
- **Container death (H8).** `bridge_clone_destroy` (`if_bridge.c:904`) and
  `lagg_clone_destroy` (`if_lagg.c:625`) purge members under the driver lock
  without the sx and only later `if_detach`; `vlan_clone_destroy`
  (`if_vlan.c:1367`) unconfigures, then detaches. The shared sx therefore does
  not exclude them. Each softc gains a `dying` flag (`sc_dying`,
  `sc_dying`, `ifv_dying`), set **under the driver lock before the purge**
  (rev 1.2, N11: the bridge's span add, `bridge_ioctl_addspan`, `:2017`,
  tests it too);
  every helper and name path tests it under the same lock and refuses with
  `ENXIO`. Once set, no member, port or parent can be added, so nothing can
  point at the freed softc. This also closes the same window on the name path
  (upstream shape), recorded as an upstream-shaped fix in NS3.
- Nothing in the bodies takes `ifnet_detach_sxlock` exclusive (MTU,
  capability and promiscuity changes go to the member's `if_ioctl`) [I],
  pinned by NS3-9 under WITNESS.

Bodies, run unchanged: bridge add everything after `ifunit()` in
`bridge_ioctl_add` (`:1329-1525`), delete `bridge_delete_member` after the
lookup, static add/delete the bodies of `bridge_ioctl_saddr`/`daddr`; vlan the
`SIOCSETVLAN` body after `ifunit_ref` (`if_vlan.c:2326-2350`); lagg the
`SIOCSLAGGPORT`/`DELPORT` bodies after `ifunit_ref` (`if_lagg.c:1624-1700`).

### 4.6 Owner coordination point OC-1: `sys/net/if_bridge.c` (widened, H1, H8)

The owner's uncommitted draft in `if_bridge.c` and `bridge.4` adds
`pfil_local_phys_out` and passes ARP to enabled link-layer pfil hooks in
`bridge_pfil`. This design does not build on it; OC-1 is coordination with
that draft. What the fabric needs from `if_bridge.c`, against `acd963c3153`:

1. **Member-input link-layer filtering before learning (H1).** In
   `bridge_input` (`:2800`), **before the `GRAB_OUR_PACKETS` loop**
   (`:2973-3047`), so ahead of both learning sites (`bridge_rtupdate` in
   `GRAB_OUR_PACKETS` at `:2980` and in `bridge_forward` at `:2677`; rev 1.2
   N11), run the
   link-layer pfil input hooks (`V_link_pfil_head`, where pf_ether hooks,
   `pf_ether.c:1375-1388`) on the frame with the **member** as the interface,
   for every ethertype including ARP and REVARP. A `PFIL_DROPPED` frame is
   neither learned nor forwarded; `PFIL_CONSUMED` is consumed. Controlled by a
   per-vnet sysctl (`net.link.bridge.pfil_member_l2`, default 0, so a host
   that does not set it sees no change). Today link-layer pfil runs only on
   output with `pfil_layer2` (`:3989-3998`) and never on a bridged input frame
   (`if_ethersubr.c:621-623`, `:822`).
2. **`pfil_onlyip=1` keeps its meaning** (drop non-IP at the IP pfil stage,
   `:3984`) while ARP and REVARP have been decided by item 1. The fabric sets
   `pfil_onlyip=1`.
3. The add and delete bodies split from their name lookups (4.3).
4. The static-entry bodies by member pointer (4.2).
5. `sc_dying` set under `BRIDGE_LOCK` in `bridge_clone_destroy` before the
   purge, tested by every member path and by span add (4.3, H8, N11).
6. `bridge_member_p` set at load, cleared at unload before the softcs go.
7. The bridge flags body for `IFBRF_VLANFILTER` and the default PVID, by
   pointer (`IFNIOC_BRIDGE_VLANFILTER`, 4.2, N7).

The draft already touches the ARP return in `bridge_pfil` (item 1's
neighbourhood). Who lands items 1-7, and their order relative to the draft,
is the owner's call (Q10). NS3 lands vlan and lagg first; its bridge part
waits for OC-1. **NB1 claims MAC and ARP anti-spoofing only when items 1, 2
and 4 are in** (pins NB1-6).

## 5. pf for one stack by descriptor (slice NS4)

Current-tree locations (2026-12-22): the 5BSD attachment and fresh/binding
state machine are in `sys/netpfil/openbsd-pf/pf_freebsd.c`; jail OSD hooks
are in `sys/netpfil/openbsd-pf/pf_jail.c`. The public ioctl definitions are
in `contrib/openbsd-pf/sys/net/pfvar.h`, included by the shim at
`sys/netpfil/openbsd-pf/include/net/pfvar.h`. The historical paths and line
numbers below identify the design baseline; use these current locations
for implementation. `DIOCBINDJAIL` currently occupies request 235; request
236 is not yet defined there.

### 5.1 `DIOCBINDVNET`

```c
struct pfioc_bindvnet {
	int		pbv_vfd;	/* vnet descriptor with VNR_PF */
	uint32_t	pbv_scope;	/* PFS_* classes, immutable */
	uint32_t	pbv_spare[2];
};
#define	DIOCBINDVNET	_IOW('D', 236, struct pfioc_bindvnet)	/* 5BSD */
```

On a fresh descriptor only, sharing `pf_fbsd_bindjail`'s
`PF_FBSD_FRESH -> PF_FBSD_BINDING` machine (`pf_freebsd.c:1405-1446`): the
second bind of either kind is `EBUSY`. Order: fresh (`EBUSY`); scope known
and nonzero, spare zero (`EINVAL`); `fget(pbv_vfd, CAP_IOCTL)`, `EBADF`,
`ENOTCAPABLE`, `EINVAL`; `VNR_PF` (`ENOTCAPABLE`); prison alive (`ESRCH`);
`V_pf_fbsd_ready` (`ENXIO`). Then `prison_hold`, `po->bound`, `po->vnet`,
`po->scope`, published by the release store of `PF_FBSD_USED`.

**Write authority comes from the vnet descriptor.** A bound scoped
descriptor passes `flags | FWRITE` for in-scope commands to `pfioctl` **and
to `pf_eth_ioctl(cmd, data, flags, ...)`** (L2), whatever mode `/dev/pf` was
opened in, so the open is read-only and nothing holds a writable unbound host
pf descriptor. The non-default-vnet `DIOCSETLIMIT` quota path checks no
`FWRITE` today; that is pre-existing and harmless (`pf_quota_setlimit`'s
equality rule) and stays as it is (L2).

**Handing a bound descriptor out (H7).** Capsicum ioctl limits only shrink,
and an unbound read-only host descriptor would read host pf. So a bound
descriptor is always produced by the party that opened `/dev/pf`, from a vnet
descriptor the requester passes:
1. open `/dev/pf` read-only (BSDFilesystem isolated open, as
   `network_pf_open`);
2. `DIOCBINDVNET` with the requester's `VNR_PF` vnet descriptor and scope;
3. `cap_ioctls_limit` to exactly the scope's command set (5.2), `CAP_READ |
   CAP_FSTAT | CAP_IOCTL`, `XFER_ONCE`;
4. hand it back. The opener never sees the stack's contents.

### 5.2 Scope classes (literal, fail closed)

Checked in `pf_fbsd_ioctl` (`:1609`) before the securelevel table; a command
in no granted class is `EPERM`.

| Class | Bit | Commands |
|---|---|---|
| `PFS_READ` | 0x01 | `DIOCGETRULES`, `DIOCGETRULE`, `DIOCGETSTATE`, `DIOCGETSTATUS`, `DIOCNATLOOK`, `DIOCGETSTATES`, `DIOCGETSTATESEXPORT`, `DIOCGETTIMEOUT`, `DIOCGETLIMIT`, `DIOCGETRULESETS`, `DIOCGETRULESET`, `DIOCRGETTABLES`, `DIOCRGETTSTATS`, `DIOCRGETADDRS`, `DIOCRGETASTATS`, `DIOCRTSTADDRS`, `DIOCGETSRCNODES`, `DIOCIGETIFACES`, `DIOCGETSYNFLWATS`, `DIOCGETSTATELIM`, `DIOCGETNSTATELIM`, `DIOCGETSOURCELIM`, `DIOCGETNSOURCELIM`, `DIOCGETSOURCE`, `DIOCGETNSOURCE`, `DIOCGETQUEUES`, `DIOCGETQUEUE`, `DIOCGETQSTATS`, `DIOCGETETHRULES`, `DIOCGETETHRULE`, `DIOCGETETHRULESETS`, `DIOCGETETHRULESET`, `DIOCXEND` |
| `PFS_RULES` | 0x02 | `DIOCXBEGIN`, `DIOCXCOMMIT`, `DIOCXROLLBACK` (any element type), `DIOCADDRULE`, `DIOCCHANGERULE`, `DIOCADDETHRULE`, `DIOCADDSTATELIM`, `DIOCADDSOURCELIM` |
| `PFS_TABLES` | 0x04 | `DIOCRCLRTABLES`, `DIOCRADDTABLES`, `DIOCRDELTABLES`, `DIOCRCLRTSTATS`, `DIOCRCLRADDRS`, `DIOCRADDADDRS`, `DIOCRDELADDRS`, `DIOCRSETADDRS`, `DIOCRCLRASTATS`, `DIOCRSETTFLAGS`, `DIOCRINADEFINE` |
| `PFS_STATES` | 0x08 | `DIOCCLRSTATES`, `DIOCKILLSTATES`, `DIOCCLRSRCNODES`, `DIOCKILLSRCNODES`, `DIOCCLRSOURCE`, `DIOCCLRSTATUS`, `DIOCUDPSTATECOND` (L1, `pfvar.h:1564`) |
| `PFS_CONTROL` | 0x10 | `DIOCSTART`, `DIOCSTOP`, `DIOCSETSTATUSIF`, `DIOCSETTIMEOUT`, `DIOCSETREASS`, `DIOCSETSYNFLWATS`, `DIOCSETSYNCOOKIES`, `DIOCSETIFFLAG`, `DIOCCLRIFFLAG`, `DIOCSETDEBUG`, `DIOCSETLIMIT` (quota path) |
| never | - | `DIOCBINDJAIL`, `DIOCBINDVNET` (`EBUSY`), `DIOCADDSTATE`, `DIOCSETHOSTID`, `DIOCOSFPFLUSH`, `DIOCOSFPADD`, `DIOCOSFPGET`, `DIOCADDQUEUE` (`EOPNOTSUPP` already: no queueing on 5BSD) |

The table classifies all 78 `DIOC*` commands. The scope is a whole stack;
anchor confinement is not offered. Every allowed command acts on per-vnet
state (`openbsd_compat.h:1426-1476`). **Cross-stack work:** `DIOCADDRULE`
and `DIOCCHANGERULE` whose rule has a jail match (`rule.jail` with a name or
a jid other than `PF_JAIL_NOJID`) are `EPERM` on a scoped descriptor; jail
matches queue a resolve task over every vnet.

### 5.3 Transactions, lifetime and units (M5)

Transactions are the OpenBSD ones, `PF_TRANS_ETH` included. Close runs
`pfclose` for open tickets (an abandoned transaction rolls back). Committed
rules outlive the descriptor and live until the stack dies. `/dev/pf`
units are a global bitmap of 1023 (`PF_FBSD_UNITS`, `:1308`): the fabric
opens, binds, commits and closes **per transaction** and holds no pf
descriptor between transactions; at most `fabric.threads` are open at once
(7.5).

**Bound-unit cap (rev 1.2, N4).** BSDNetwork cannot see when a client closes
a descriptor it handed out, so the bound is the kernel's: a per-prison count
of `/dev/pf` units bound to that prison, kept by pf (in pf's jail OSD slot,
`pf_jail.c`, under `pf_units_mtx`), charged by `DIOCBINDVNET` and
`DIOCBINDJAIL` to `po->bound` and released in `pf_fbsd_dtor` (`:1333`). Over
`net.pf.bound_units_max` (a `CTLFLAG_RWTUN` sysctl of vnet0, writable only by
the host; default `PF_FBSD_UNITS / 16`, documented in pf.4 as a share of the
unit space, not a guess at a workload) the bind fails `EAGAIN` and the
descriptor stays fresh. So one client stack holds at most that many units
however many descriptors BSDNetwork issued, and unbound host descriptors
(host `pfctl`, `OpenStates` before its bind) are not charged. BSDNetwork
counts `OpenStackPf` issuance per session (`pf_stack_per_session`).
**Rev 1.3 (P3):** per-session counting does not bound the total (a client can
open another session, and `CreateStack` stacks live in the client's hands),
so BSDNetwork keeps, for each stack it issues, a non-owning `vnet_open`
descriptor with `VNR_INFO` only, watches its hang-up (`EVFILT_READ`/`EV_EOF`
at removal, 2.3) on its kqueue, and counts **live** stacks per label against
the label's `stack_max`; `OpenStackPf` is issued only for a stack the label
holds live (the request's vnet descriptor must name one of them, compared with
`cmp` on the kept descriptor). At configuration load BSDNetwork refuses a
configuration unless

  `threads` + Σ over `pf_stack` labels (`stack_max` × `net.pf.bound_units_max`)
  ≤ `PF_FBSD_UNITS` − `fabric.pf_host_reserve`

(read `net.pf.bound_units_max` at load; a later host change to it is logged
and the check re-run). The kernel charge also changes the existing
`OpenStates` path: its `DIOCBINDJAIL` is now charged to the client's jail, so
a vnet jail already holding `bound_units_max` bound descriptors gets
`EAGAIN` from `OpenStates` (pinned, NB1-19).

### 5.4 Securelevel (L3)

The effective securelevel is the stricter of the caller's prison and the
bound prison (`:1631-1633`). Above securelevel 1, `pfioctl` admits only its
listed commands (`pf_ioctl.c:2232-2287`): reads plus some table address
changes, `DIOCSETDEBUG`, `DIOCSETSTATUSIF`, `DIOCCLRSTATUS`,
`DIOCSETIFFLAG`/`DIOCCLRIFFLAG`, `DIOCCLRSRCNODES`; no rule or table
creation or ruleset commit. So a host at securelevel 2 or higher cannot
install port policy, and the fabric reports itself unavailable at start
(7.9).

### 5.5 ARP sender match (NS4, second commit) and announce frames

5BSD's `pf_ether.c` gains `arp-spa <table>` / `arp-spa ! <table>` on ether
rules: the sender protocol address of an Ethernet/IPv4 ARP or REVARP frame
(`ar_hrd` Ethernet, `ar_pro` IPv4, `ar_pln` 4); a malformed or truncated
frame does not match a positive form and matches a negative one. Fields in
`struct pf_eth_rule` (5BSD block), `pfctl_ether.c`, validated in
`pf_eth_rule_check` (`pf_ether.c:624`). On a bridge member it is evaluated
only with OC-1 item 1. IPv6 ND target spoofing is not covered (R5). Shaping
is dummynet through a `jail_socket` raw socket (R7).

## 6. tap and tun by descriptor (slice NS5)

### 6.1 Data descriptors (H2, L8, L11)

`ifnet_derive(fd, 0, IFNET_DERIVE_DATA)` (flag 0x200; with
`IFNET_F_CLOEXEC`/`CLOFORK`) on a tun/tap descriptor holding `IFNR_DATA`
(0x8000, mint privilege none) returns a **data descriptor**: `DTYPE_IFNET`
with data fileops, no `IFNR_*` rights, and `KF_IFNET_DATA` in descriptor
metadata. The core's non-NULL provider pointer identifies a data descriptor;
no additional user-supplied creation flag is needed.

- **Optional module lifetime (2026-12-22).** A core registry holds the
  tun/tap provider operations. Acquire pins the provider before calling open;
  retain that reference until after close returns into core code, including
  when the interface has already been destroyed. Unregister refuses `EBUSY`
  while any reference remains; the driver's MOD_UNLOAD must honor this.
  The compatibility aliases `if_tun` and `if_tap` use explicit resource-free
  load/unload handlers: NULL selects the kernel's unload-refusing default.
  Load these aliases before `if_tuntap`, so the linker's reverse load order
  runs the real driver's potentially failing unregister before removing
  either alias. After unregister succeeds, alias unload cannot fail.
  This protects callback code without keeping an interface busy. Open runs
  under the shared interface-detach interlock; descriptor installation and
  failure cleanup run after dropping it, because closing a transient tap can
  destroy the interface. A private provider handle owns the softc pointer,
  hang-up and softc-list link described below; core fileops keep that handle
  and the pinned operations. The core retains a separate ifnet reference for
  stable descriptor metadata. `IFNR_DATA` is included in `IFNR_ALL`.
- **Open** is the state change of `tunopen` without its busy hold:
  `TUN_INITED` (`ENXIO`), exclusive `TUN_OPEN`/`TUN_DYING` (`EBUSY`), link up,
  `tun_pid`, `TUN_OPEN` (`if_tuntap.c:1252-1287`) **except `tun_busy_locked()`
  at `:1267`, which must not be copied** (L11). The KPI looks names up with
  `ifp->if_vnet`, not `TD_TO_VNET(td)` (`:1240`, L8).
- **State in the descriptor (rev 1.2, N5).** The data descriptor holds
  `ifd_tun` (the softc pointer) and `ifd_hup` (hang-up), and is linked on a
  new softc list `tun_datadescs`; all three are written under `TUN_LOCK`. The
  softc is freed after `tun_destroy` by `NET_EPOCH_CALL(tunfree)`, so a
  pointer that is non-NULL inside a net epoch section points at live memory.
- **Each call** (`read`, `write`, `poll`, `kqfilter`, `ioctl`), as `tunopen`
  enters (`:1232-1238`): `NET_EPOCH_ENTER`; load `ifd_tun`; NULL or `ifd_hup`
  means hung up (below); else `TUN_LOCK`, refuse `ENXIO` if `TUN_DYING`, take
  `tun_busy`, `TUN_UNLOCK`; `NET_EPOCH_EXIT`; call the driver's
  `tunread`/`tunwrite`/`tunpoll`/`tunkqfilter`/`tunioctl` with the
  interface's cdev; `tun_unbusy` at the end. The busy count lasts for the
  call only.
- **`tunread`'s sleep loop** (`if_tuntap.c:2045-2061`) gains an exit: after
  every wakeup, before dequeuing again, if `TUN_DYING` is set or the calling
  data descriptor is hung up (passed in by the KPI), it unlocks and returns 0
  (end of file). A blocking reader thus drops its busy count and
  `tun_destroy`'s wait (`:682`) ends. Path opens see the same `TUN_DYING`
  exit, which upstream's destroy reaches only after `destroy_dev`; for them
  it ends the read with EOF one step earlier, with no other change.
- **Destroy (2026-12-22 driver-lifetime correction).** `tun_destroy`
  sets `TUN_DYING` under `TUN_LOCK` and wakes blocked readers **before**
  waiting for `tun_busy == 0`. Keep data-descriptor links and pointers intact
  during this drain. Admission rejects `TUN_DYING`; the read loop's dying
  check returns EOF and releases its per-call busy hold, so a descriptor's
  mere existence cannot prevent the drain. If `cv_wait_sig` interrupts a
  `may_intr` destroy, clear `TUN_DYING` and return the error without having
  permanently hung up those descriptors. After a successful drain, still
  under `TUN_LOCK`, mark each descriptor hung up, clear its softc pointer,
  unlink it, and notify readers/pollers/knotes before freeing driver state.
  Owning close, `IFNIOC_DESTROY`, `UnplugPort`, VNET teardown and broker exit
  do not wait for data-descriptor close. After committed hang-up: reads
  return 0, writes return `ENXIO`, and poll returns `POLLHUP`.
- **Close (2026-12-22 driver-lifetime correction).** Enter `NET_EPOCH`,
  load `ifd_tun`, and, if non-NULL, take `TUN_LOCK` and recheck it. If it is
  still linked, acquire a temporary close busy reference, unlink it and
  clear its pointer before unlocking and leaving the epoch. Close admission
  must be permitted even while `TUN_DYING` is draining: it is a teardown
  participant, not new data I/O, and the destroy waiter must count it. Run
  the shared close body outside the epoch, with the per-call busy reference
  protecting the softc, then release that reference. The data path does not
  perform the legacy controlling-pid check and does not release a lifetime
  open busy reference (it never acquired one). A descriptor whose pointer
  was already cleared by committed destruction touches no driver state.
  Do not run `tundtor` verbatim under an epoch: its admitted-enqueue and tag-I/O
  drains use `cv_wait`, and its interface cleanup drops/reacquires `TUN_LOCK`.
- **Session cleanup at committed destroy (2026-12-22).** With a data
  session open, the busy drain can complete while `TUN_OPEN` is still set.
  After clearing the data handles, destroy takes a temporary busy reference
  and runs shared session close itself: transmit/tag drain, queue and link
  cleanup and binding reset must not be skipped merely because no pathname
  lifetime hold exists. Shared close does not initiate transient destruction
  when `TUN_DYING` already denotes an active destroy. A data close initiating
  transient destruction retains an ifnet reference and uses the interlocked
  pointer-based destroy helper; it must not access softc or an unreferenced
  cloner after dropping its last busy hold.
- **Kqueue teardown.** Existing driver knotes store the softc in `kn_hook`.
  Preserve `knlist_clear`/`knlist_destroy` before deferred softc free; a
  per-call kqfilter busy hold alone does not cover a retained knote. Confirm
  the event/detach behavior after removal and registration after hang-up.
  `knlist_clear` detaches old knotes and marks them `EV_EOF | EV_ONESHOT`;
  do not assume that merely issuing `KNOTE` drains their references.
- **ioctl list** (bhyve's, `net_backends.c:148-180`): `FIONBIO`, `FIONREAD`,
  `VMIO_SIOCSIFFLAGS` (`IFF_UP` only), `TAPSTAGGING`, `TAPSBINDVM`,
  `TAPSTAGGINGV2`, `TAPSV2RXFREEZE`, `TAPGV2RXQUEUED`, `TAPGIFNAME`; anything
  else `ENOTTY`.
- No stack step for data calls (the cdev is global); the derive itself takes
  step 4. Same-type DDR items 1-3; never owning. Path opens keep upstream
  semantics.

The lifetime correction above is based on the maintained driver's
`tun_destroy`, `tundtor`, `tunkqfilter` and `tunkqdetach`, and
`knlist_cleardel` in `kern_event.c`. It supersedes the earlier instruction to
unlink data descriptors before an interruptible busy drain and to execute the
close body inside an epoch. Required qualification includes a blocked reader
released by destruction; an interrupted destroy leaving the descriptor
usable; concurrent last close and destroy without a leaked busy/open state;
and retained read/write knotes plus post-hang-up registration. These are
requirements, not completed tests. Transient-tunnel close/destruction must
also preserve its existing deferred-device-destroy ordering.

### 6.2 Descriptor-only taps

`IFNET_F_NOPATHOPEN` (create flag 0x8): the softc carries `TUN_NOPATHOPEN`
and `tunopen` answers `EPERM` for a path open. Fabric taps are created so:
reachable only through data descriptors, even by root.

### 6.3 bhyve (L9)

A distinct backend entry `tapfd` in `net_backends.c` (its own `struct
net_backend` with prefix `"tapfd:"` listed before `"tap"`, so prefix
matching picks it first, `:613`), whose init parses `<n>`, `fstat`s it,
applies the tap backend's `FIONBIO`, `VMIO_SIOCSIFFLAGS` and Capsicum limits
(`:174-192`) and closes it at cleanup; data calls are the tap backend's.
`-s <slot>,virtio-net,tapfd:<n>` or `backend=tapfd:<n>`; works with `-R`
(pin NS5-7). bhyve.8 documents it. Guest announce after migration: BV1
(8.4). bpf by interface descriptor: R8.

## 7. The network fabric as BSDNetwork endpoints (slices NB0-NB2)

### 7.1 BSDNetwork as it is (`acd963c3153`) [R]

- Unit `usr.sbin/BSDNetwork/capbundle/bsdnetwork.ucl`: endpoints
  `system.Network`, `system.Network.Admin` (`system.network.admin`),
  `system.Network.PF` (`system.network.pf.read`), `system.Network.State`
  (`system.network.observe`); `user = "capability"`, `restart =
  "on-failure"`, `protect` list, `limits { nofile = 1024; nproc = 128; core =
  0; }`, no `capabilities`. Policy `bsdnetwork.conf`: `default` and
  per-label `clients{}` keyed by the SwitchBoard manifest label.
- `networkcmp.c` `main()` (`:1790`): policy, `service_acquire`, provider
  create and authorize, `service_provider_protect(EXTERNAL | NOPRIVS |
  NOEXEC)`, four listeners, capability mode, one kqueue. Each accept gives a
  `service_identity` (`client_label`, `rights`, `service_name`).
- Admission: `NETWORKCMP_MAX_WORKERS` 4096, `NETWORKCMP_MAX_LABEL_WORKERS` 64
  per label (`net_worker_admit`, `:1756`); workers tracked by process
  descriptor (`net_worker_remove`, `:1771`).
- Workers: `start_session` (`:1603`) pdforks per session; the worker enters
  capability mode with `NOPRIVS|NOFORK|NOIPC|NOEXEC` (`worker`, `:1550`),
  audits through `auditcmp` (`audit_policy`, `:639`). `start_pf_session`
  (`:1717`) opens `/dev/pf` through BSDFilesystem (`network_pf_open`,
  `pf_session.c`, read-only, limited to `DIOCGETSTATES` and `DIOCBINDJAIL`,
  `XFER_ONCE|CLOFORK_ONCE`), binds by the stamp's `prison_id`
  (`pf_bind_client`) and narrows.
- Probes `bsdnetwork_provider.d`/`bsdnetwork_probes.h`; FIDL `bsd.network.v1`
  in `lib/libnetworkcmp/networkcmp.fidl`.

### 7.2 What is added

| Piece | Form |
|---|---|
| `system.Network.Fabric` | endpoint, `requires = ["system.network.fabric"]`; protocol `NetworkFabric` (`@available(platform="bsd", added=2)`) |
| `system.Network.Stack` | endpoint, `requires = ["system.network.stack"]`; protocol `NetworkStack` |
| `system.Network.PF` | new method `OpenStackPf` (5.1 pattern) |
| Fabric worker and spawner | 7.3 |
| Keeper | main keeps the fabric's owning descriptors (7.8) |
| Policy | `bsdnetwork.conf` `fabric { }` and `clients{}` dimensions (7.5) |
| Unit | `capabilities { system = ["network"]; }`, `interfaces`, derived `nofile` (7.4) |

### 7.3 Worker model (M7)

The existing model stays: main accepts, checks the resolved name, applies
admission and label policy, gives each session to a worker, tracks workers
by process descriptor. Changes:

1. **Spawner and fabric worker.** Before `service_provider_protect()`
   applies `NOPRIVS`, main pdforks a **spawner** that
   only forks fabric workers on request and returns their process descriptor;
   the spawner forks the first **fabric worker**. Both enter capability mode
   with `EXTERNAL | NOEXEC` (the spawner without `NOFORK`, the fabric worker
   with it), never `NOPRIVS`. Neither has a listener.

   **Rev 1.6 (round 2; simplifies rev 1.5): the `NETWORK` token.**
   SwitchBoard delivers the `NETWORK` gate token to main as a bootstrap
   capability. The manifest lists the gate in a new `capabilities` key,
   `inherit = ["network"]`, so delivery leaves close-on-fork unlocked for
   this token only (GP4-OC-1 item 6).
   - **Rev 1.7 (R3-M2): libservice must not keep a copy.** On dev,
     `service_authorize_capabilities` closes the bootstrap descriptors and
     keeps private dups in its tracked activated set
     (`libservice.c:2240-2263`). `service_after_fork_child` closes that set
     in children (`:861-866`).
     - `service_provider_authorize_capabilities` therefore does **not**
       activate gates listed in `inherit`: no `AUTHORIZE`, no tracked dup.
       The `NETWORK` gate has no image-path consumer.
     - Main takes the descriptor with the new
       `service_system_token_take(SYS_GATE_NETWORK, &fd)`, which returns the
       delivered descriptor and leaves no libservice copy (GP4-OC-1 item 6).
   - **Fork window (R3-L8).** Main runs the sequence take, clear
     `FD_CLOFORK`, pdfork the spawner, `close(fd)` first in `main()`, while
     it is still single-threaded: before any thread, pool, worker or
     listener exists, and before `service_provider_protect()` applies
     `NOPRIVS`. No other fork can occur in that window.
   - The spawner keeps the inherited descriptor outside any libservice
     tracked set. It sets close-on-fork again, and clears it only around
     each fabric-worker fork, so the fabric worker inherits the token. A
     spawner restart cannot happen without main, and main no longer has the
     token, so a spawner death ends BSDNetwork (7.3's existing rule).
   - **Main holds no token; fabric authority is reachable only through the
     fabric worker's protocol** (R3-L8). Main drives the fabric by design,
     so a compromised main can request what the fabric protocol offers,
     under the fabric worker's own checks, but cannot mint by itself. A
     compromised session worker holds no token either.
   - A fabric worker's death closes its copy; its replacement inherits a new
     copy from the spawner. No `SYS_OP_DERIVE` or `SYS_OP_REVOKE` is used.
   - Unit stop: SwitchBoard ends the coalition, every copy closes, and the
     token dies. Every fabric-minted descriptor then stops granting
     (7.4(ii), round-2 M6).

   **Rev 1.4 correction (GA2).** Rev 1.3 said `NOPRIVS` is "per process and
   inherited by pdfork". On dev it is not inherited: `cp_process_fork`
   copies only `CP_SF_PTRACE` (`mac_capability_capprotect.c:637-678`;
   `mac_capability_capprotect.4` "Only ptrace is inherited"). Main applies
   `NOPRIVS|NOEXEC` without `NOFORK` (`networkcmp.c:1840-1842`), so on dev a
   compromised main could pdfork a child without `NOPRIVS`. That child has
   main's image id, so it holds `SYS_GATE_NETWORK`'s grant (7.4). With it,
   the child could call `ifnet_create_child` on a delivered parent and mint
   marked descriptors: fabric-worker authority. This design therefore
   requires **GP2** (`global-privileges-slices.md`): `NOPRIVS` becomes the
   credential property `CRED_FLAG_NOPRIVS`, set when the shield is applied,
   kept by `crcopy`, and inherited by fork and exec. The spawner and the first
   fabric worker are forked **before** main applies `NOPRIVS`, so they carry
   no flag, as intended. Every later fork of main or of a session worker
   does. The fork order above is therefore load-bearing. NB1 pins it
   (NB1-1b), and `networkcmp.c` keeps a comment saying the order must not
   change.
2. **Sessions.** Main admits a Fabric or Stack session with the existing
   counters (the session counts against its label until the fabric worker
   reports it closed on the control channel) and passes the channel end to
   the fabric worker (`CHAN_MOVE`).
3. **No head-of-line blocking.** The fabric worker's event loop only
   receives and replies; kernel operations run on a bounded pool of
   `fabric.threads` threads (default the number of CPUs at start, from
   `kern.smp.cpus`; configurable), with per-object ordering (one queue per
   network and per port), so a slow vnet creation (R13) delays only its own
   network. The client's 30 s per-call budget (`libnetworkcmp`) is the bound
   a slow operation is measured against; an operation still running when the
   client gives up completes and is journalled (7.6).
4. **Main never closes a kept descriptor** while running (owning closes run
   `prison_remove`, `if_detach` and `NET_EPOCH_WAIT` synchronously). To
   destroy an object the fabric worker asks main to return its descriptor and
   closes it on a pool thread. Main closes kept descriptors only at exit.

If the fabric worker exits, main closes the fabric sessions (clients get
`ECONNRESET`), asks the spawner for a new worker and hands it the kept set. A
spawner death ends BSDNetwork (exit; SwitchBoard restarts the unit, 7.9).

### 7.4 Privileges: what is new, and why it is narrower than root (M1, M2, M11)

BSDNetwork stays `user = "capability"`, in capability mode, with `NOPRIVS`
on every process except the spawner and the fabric worker. New:

1. **Gate `SYS_GATE_NETWORK`** (0x2000, `"network"`, `SYS_GATE_ALL`
   0x3ffb), declared by `capabilities { system = ["network"]; }` and minted
   by Capsule as `SYS_GATE_JAIL` is for BSDNamespace. The existing
   `sys_mac_priv_grant` (`mac_capability_system.c:1807-1813`) is extended to
   grant exactly the privileges below. **Rev 1.5 (review H3): it never grants
   by image id.** After GP4-OC part 1 (`global-privileges-slices.md` rev
   2.2, GP4-OC-1) the
   `NETWORK` token is the fabric worker's authority, and the grant has two
   forms:
   - **(i) At mint.** Inside a gate operation of a `NETWORK` token:
     `TDP2_GATEOP` with `td_gateop` naming that token. The fabric worker's
     pool threads enter the operation with `SYS_OP_ENTER` on the token
     around each mint system call (`vnet_create`, `ifnet_create_at`,
     `ifnet_open_at`, `ifnet_derive_at`, `ifnet_create_child`) and leave
     with `SYS_OP_LEAVE` (GP4-OC-1). **Rev 1.6 (R2-M2):** the grant applies
     only to `priv_check_cred(cred, …)` with `cred == td->td_gateop_cred`.
     **Rev 1.7 (R3-M1):** the mint system call sets that field to its mint
     copy at entry and clears it at return, so the system call's own checks
     (`PRIV_NET_IFCREATE`, `PRIV_NET_IFDESTROY`, `PRIV_NET_VNET`) and
     `ifdesc_mint_check`/`vnetdesc_check_rights` are all covered (2.2 rule
     1). Any other check made while entered gets nothing: `ifdesc`
     operations under other descriptors' credentials, `jail_socket`, the
     thread's other syscalls. A mint whose checks were satisfied this way
     records it on the new descriptor: `IFDF_GATEGRANT` in `ifd_flags`,
     `VNDF_GATEGRANT` in `vd_flags`, plus a reference to the minting
     token's **liveness cell** (rev 1.7, R3-L1; slices GP4-OC-1 item 2).
   - **(ii) At use.** Inside a descriptor operation (`TDP2_DESCOP`, CP1 C2)
     on a descriptor carrying `IFDF_GATEGRANT`/`VNDF_GATEGRANT`, for a
     privilege in that descriptor's own minted set (`td_descop_privs`, CP1
     C1), with **`cred == td_descop_cred`** (the descriptor's own `f_cred`;
     rev 1.7, R3-L2), **and only while the minting token's liveness cell
     is not dead** (one atomic load, no lock; rev 1.7, R3-L1). A session
     worker (the unprivileged `capability` user) can then use a fabric-minted
     descriptor for exactly its rights. Derived descriptors keep the flag,
     the token reference and their narrowed rights.
     - **Consequence, by design:** when the token dies (unit stop; every
       copy closed), privileged operations through every fabric-minted
       descriptor stop (`EPERM` from the handler's check). Unprivileged
       operations (`IFNR_INFO`, data descriptors) continue.
   - **(iii) Mint through a `GATEGRANT` source (rev 1.8, R3F-M2).** A mint
     whose source descriptor carries `VNDF_GATEGRANT`/`IFDF_GATEGRANT` and
     whose cell is live is covered. Sources are:
     - the vnet descriptor of `ifnet_create_at` or `ifnet_open_at`;
     - the interface descriptor of `ifnet_derive_at`.

     The grant is for the mint copy (`td_gateop_cred`, taken from that
     source's `f_cred` per 2.6 item 8 and 3), and only for privileges in
     **the minted privileges of the right the mint uses** (rev 1.9, FC2-M2;
     never the union of the source's rights), recomputed from that right
     at the mint:
     - `ifnet_create_at`: the `VNR_IFCREATE`/`VNR_IFCREATE_BASIC` row
       (2.3), which applies only to the interface this call creates;
     - `ifnet_open_at`: the `VNR_IFOPEN` row, which is empty, so privileged
       rights are `EPERM` even if the same descriptor holds
       `VNR_IFCREATE*`;
     - `ifnet_derive_at`: the source interface descriptor's minted set
       (`ifd_mintprivs`).

     The new descriptor takes the flag and the same cell.
     - This is what lets a tokenless `NetworkStack` client run
       `ifnet_create_at(epair)` with its `VNR_IFCREATE_BASIC` descriptor
       (whose rev 1.8 mint privileges include `PRIV_NET_IFDESTROY` and the
       3.6 child-allowlist privileges, 2.3), and lets a holder
       `ifnet_derive_at` a fabric tap into another stack (NB1-17).
     - A `NOPRIVS` caller is still refused by capprotect (conditions
       (1)/(2); a mint is not a descriptor operation, so CP1 does not apply).
     - `DIOCBINDVNET` (`VNR_PF`) makes no privilege check at bind (5.1), so
       it needs no grant.
   - **`NOPRIVS` (rev 1.6, R2-H4, simplified):** the grant is a
     `mac_priv_grant`, and capprotect runs before it. No gate relaxes
     capprotect. A `NOPRIVS` process that holds and enters a `NETWORK` token
     **cannot mint**: its mint credentials are copies carrying
     `CRED_FLAG_NOPRIVS`, refused at condition (3). This is stated and
     pinned (slices OC-14). It is the intended outcome: only the fabric
     worker, which never applies `NOPRIVS`, mints.

   No other credential of the BSDNetwork image receives anything. A fork
   child of main or of a worker holds no `NETWORK` token context and no
   descriptor operation, so it gets nothing; with GP2 it also carries
   `CRED_FLAG_NOPRIVS`. The list is **derived from the rights the fabric and
   `NetworkStack` hand out** (M1):

   | Right handed out | By | Privileges |
   |---|---|---|
   | `IFNR_FLAGS` | fabric taps, bridge, uplinks; stack epair | `PRIV_NET_SETIFFLAGS` |
   | `IFNR_MTU` | same | `PRIV_NET_SETIFMTU` |
   | `IFNR_NAME` | fabric taps | `PRIV_NET_SETIFNAME` |
   | `IFNR_ADDR` | stack epair `b` | `PRIV_NET_ADDIFADDR`, `PRIV_NET_DELIFADDR` |
   | `IFNR_JOIN` | taps, uplinks, stack epair `a` | `PRIV_NET_SETIFMTU`, `PRIV_NET_SETIFCAP`, `PRIV_NET_SETIFFLAGS` |
   | `IFNR_MEMBERS` | tenant bridges | `PRIV_NET_BRIDGE`, `PRIV_NET_HWIOCTL`, `PRIV_NET_LAGG` |
   | `IFNR_VMOVE`, `VNR_IFMOVE` | taps, uplinks; fabric stacks | `PRIV_NET_SETIFVNET` |
   | `IFNR_DESTROY` | fabric objects | `PRIV_NET_IFDESTROY` |
   | owning creates, `VNR_IFCREATE[_BASIC]`, `IFNR_SPAWN` use | fabric; stack clients (basic) | `PRIV_NET_IFCREATE` |
   | `VNR_PF`, `VNR_SYSCTL`, `vnet_create` | fabric stacks; stack clients (`VNR_PF` only) | `PRIV_NET_VNET` |
   | `IFNR_INFO`, `IFNR_DERIVE`, `IFNR_DATA`, `VNR_INFO/SOCKET/IFOPEN/IFMINT/DERIVE` | | none |

   Granted: `PRIV_NET_VNET`, `PRIV_NET_IFCREATE`, `PRIV_NET_IFDESTROY`,
   `PRIV_NET_SETIFFLAGS`, `PRIV_NET_SETIFMTU`, `PRIV_NET_SETIFNAME`,
   `PRIV_NET_SETIFCAP`, `PRIV_NET_SETIFVNET`, `PRIV_NET_BRIDGE`,
   `PRIV_NET_HWIOCTL`, `PRIV_NET_LAGG`, `PRIV_NET_ADDIFADDR`,
   `PRIV_NET_DELIFADDR`. Not `SETLLADDR`, groups, `SETIFPHYS`, ND6, raw or
   sysctl privileges. `priv_check_cred` reaches the grant only after
   `mac_priv_check` (`kern_priv.c:174`) and,
   for a jailed credential, only after `prison_priv_check` allowed it (every
   listed privilege is in the `PR_VNET` list, so a credential re-homed into a
   fabric stack keeps the grant there and nowhere else).

   **Rev 1.4 (GA2, GA3), revised in rev 1.5: what "NOPRIVS processes stay
   refused" requires.** In rev 1.4 the grant was keyed to the image id; rev
   1.5 removes that (above). On dev, capprotect refuses only in the
   restricted process's own thread, and only for that process, not its fork
   children. The statement holds with GP2:
   - (a) `CRED_FLAG_NOPRIVS` makes fork children of main and of the session
     workers refused, and also every credential they later create (sockets,
     files, mints);
   - (a') capprotect also refuses on `td_realucred`'s flag (rev 1.5, H1), so
     a fork child cannot exercise a foreign credential (`f_cred`, a jail
     descriptor minter) that its parent could not;
   - (b) netlink records the sender's restriction at send time
     (`nl_sosend`, `netlink_domain.c:615`, in the sender's thread; rev 1.4
     wrongly named it `nl_pru_send`), so a command queued from a
     `NOPRIVS` sender is refused in the netlink taskqueue even on a socket
     made before `NOPRIVS`. On dev the taskqueue thread runs with pid 0 and
     no shield (`netlink_domain.c:409-413`, `netlink_glue.c:86-88`).

   Capability mode already keeps the workers from creating netlink, raw or
   route sockets (no `PR_CAPATTACH`). (b) covers a netlink socket a worker
   was passed, and non-capability-mode `NOPRIVS` processes generally.
   Exemptions remain only for credentials minted as descriptor authority
   (CP1, narrowed: 13). Rev 1.6: gate tokens give no `NOPRIVS` exemption
   (owner question Q-M, recommendation revised to "no exemption").
2. **Where the privilege travels (M2).** A fabric-minted descriptor carries
   the fabric worker's credential re-homed (2.2), so its holder exercises
   those privileges through that descriptor only. Invariant 11 says exactly
   that. Consequences bounded by rights: `NetworkStack` clients get
   `VNR_IFCREATE_BASIC` (cloners `epair`, `bridge`, `lo`; no `tap`, `gif`,
   `gre`, `vxlan`, `wg`, `pfsync`) and never `VNR_SYSCTL`.
3. **`interfaces` in the unit manifest** (SB1): SwitchBoard mints, at unit
   start, a descriptor per listed host interface with the listed rights from
   the allowlist `IFNR_INFO | IFNR_JOIN | IFNR_DERIVE | IFNR_SPAWN`, plus
   `IFNR_MEMBERS` for a bridge, and a **VLAN tag range** (`vlan_range`)
   applied with `IFNIOC_LIMIT_VLAN` before delivery (M11). These descriptors
   carry SwitchBoard's credential, but that credential is never lent to a
   child: an interface made with `ifnet_create_child` carries the **fabric
   worker's** credential and only the child allowlist `INFO|FLAGS|MTU|JOIN|
   DERIVE|VMOVE|DESTROY` (3.6, rev 1.2 N2), so no host-stack address, ND6,
   link-layer address, name, group or label change is reachable through a
   child, and the gate list bounds what the fabric's own credential mints.
4. **`nofile`** = `1024 + 8 * fabric.max_ports + 8 * fabric.max_networks`,
   computed by the capbundle tooling from the configuration.

What BSDNetwork still cannot do, with the kernel as the bound:

| Root could | BSDNetwork |
|---|---|
| Open any file or device | capability mode; `/dev/pf` only read-only through BSDFilesystem |
| Change host pf | never holds a writable unbound pf descriptor; write authority only through `DIOCBINDVNET` to its own stacks; no vnet descriptor of the host stack exists |
| Change host interfaces: addresses, routes, flags, MTU, destroy | host interfaces only as delivered (`INFO|JOIN|DERIVE|SPAWN`, `MEMBERS` on listed bridges); ID3 refuses capability-mode name ioctls; `socket(2)` for netlink and route is `ECAPMODE` (`uipc_socket.c:1118-1122`); `jail_socket` reaches only its own stacks |
| Use any VLAN on the wire | only tags inside the delivered range (`ifnet_create_child`, `vlan_parent_p` check the parent descriptor's range) |
| Create jails, attach processes, load modules, write sysctls, reboot | none of those privileges; `vnet_create` makes only network-only children of its own prison |

Residual (R3, exact; rev 1.2 N2): a compromised BSDNetwork can (a) add a
listed host interface it holds `JOIN` for to a listed host bridge it holds
`MEMBERS` for, changing host L2 topology among the administrator's listed
interfaces and the member's MTU and promiscuity; (b) create vlans with tags
inside the delivered range and epairs joined to listed bridges, set their
flags and MTU, move them into its own stacks and destroy them; (c) read and
write tenant traffic in its own stacks. It cannot put an address on any
host-stack interface, set a link-layer address, rename or relabel a host
interface, or change host routes or host pf.

### 7.5 Configuration and caller identity (H9, M5)

```ucl
clients {
	"org.example.sandboxer" { stack = true; pf_stack = true; }
}
pf_stack_per_session = 4;		# OpenStackPf issued per session (N4)
stack_max = 4;				# live CreateStack stacks per stack label (P3)
fabric {
	enabled = true;
	roles {				# manifest label -> role (launched main process only)
		"org.openstack.neutron-5bsd-agent" = "agent";
		"org.openstack.nova-compute" = "compute";
		"org.libvirt.libvirtd" = "hypervisor";
	}
	physnets {
		physnet1 { interface = "ix0"; vlan_range = "100-999"; }
		provider { flat_bridge = "bridge0"; }
	}
	stack_bridge = "bridge1";	# N3: where CreateStack epairs attach in the host;
					# P4: no host address on it, members private
	pf_host_reserve = 64;		# units kept for host tools
	max_networks = 256;
	max_ports = 1024;
	threads = 0;			# 0: kern.smp.cpus at start
	state = "/var/db/bsdnetwork/fabric";
}
```

- `stack`, `pf_stack` (default false) are new `clients{}` dimensions.
- **Roles (H9).** SwitchBoard stamps `client_label` from the requester's
  manifest label (`naming.c:593`), so every process of a unit's coalition
  shares it: bhyve under libvirtd, `qemu-img` under nova-compute. A label
  alone grants nothing. A role is granted only when the requester is the
  unit's **launched main process**, decided by SwitchBoard with FSB's
  launch-token binding (`dq-supervision-follows-responsibility.md` rev
  2.3.13, **G-1** fields and image check, **F-1.2** accessor; rev 1.2 N9):
  `launch_uniqueid`, `launch_execgen_fork` and `launch_jid` recorded from the
  child's process descriptor right after `pdfork()`, the predicate
  `svc_launch_token_image()` in `usr.sbin/switchboard/unit_token.c` (uniqueid,
  jid, execgen), applied to the lookup's stamp
  (`channel_message_audit_token`). The naming-path evaluation **shares G-1's
  `launch_execgen` latch**: the first admitted message on any path (unit
  channel or lookup) latches it, and both paths then admit only that execgen,
  which is consistent with G-1's "either path" rule. A unit whose main process
  daemonizes (forks and exits) leaves a child that is not the launched main
  process and gets no role, so the OpenStack daemons run in the foreground
  under SwitchBoard (8.1, OS1-OS3). SwitchBoard reports the outcome in
  `service_identity` as a new flag `SERVICE_IDENTITY_F_LAUNCH_MAIN` and the
  requester's `uniqueid`/`execgen` (SB1). No second mechanism.
  BSDNetwork: a Fabric session whose label is not in `fabric.roles`, or whose
  identity lacks the flag, is refused at admission (`EACCES`, logged). The
  session is bound to that `(uniqueid, execgen)`; every request's stamp must
  carry the same pair (`EPERM` otherwise), so a child or a later exec cannot
  use a passed session end.
- Limits are configuration; `/dev/pf` budget (rev 1.2 N4, rev 1.3 P3): the
  kernel's per-prison `net.pf.bound_units_max` bounds what any stack holds;
  BSDNetwork counts live stacks per label against `stack_max` (kept
  `VNR_INFO` descriptors, hang-up watched), issues `OpenStackPf` only for a
  live stack, and checks the 5.3 inequality at load.
- `stack_bridge` (P4) should carry **no host address**: client stacks attach
  to it at L2 only. The administrator connects it upstream (or not) as policy.

### 7.6 Operations (FIDL, `bsd.network.v1`)

**Idempotency (M6).** Every request carries a `request_id` (uint64). The
journal is keyed on `(role label, client uniqueid from the stamp,
request_id)` and bounded per client instance (`fabric.journal_per_client`,
derived from `max_ports`); a restarted client is a new uniqueid and gets a
fresh journal. A retry after `ECONNRESET` from the same process replays the
recorded answer. Objects are named by Neutron UUIDs and fenced by fabric
generations. No request carries pf text or a name to resolve.

**Role agent** (Neutron 5BSD agent's launched main process):

| Method | Request | Reply | Effect |
|---|---|---|---|
| `GetProtocolInfo` | - | wire version, features (`VLAN`, `FLAT`, `LOCAL`, `MAC_SPOOF`, `ARP_SPA`, `MIGRATION`), physnets | `MAC_SPOOF`/`ARP_SPA` only with OC-1 items 1, 2, 4 and NS4b |
| `EnsureNetwork` | `net_id`, segment {`type`, `physnet`, `seg_id`}, `mtu`, `isolation` | `net_gen` | 7.7; `RDOMAIN` `EOPNOTSUPP` (Q4); tag outside the physnet range `EPERM` (kernel) |
| `DeleteNetwork` | `net_id`, `net_gen` | - | `EBUSY` with bound ports |
| `BindPort` | `port_id`, `net_id`, `binding_gen`, `mac`, `fixed_ips[]`, `allowed_pairs[]` (ip, mac), `security_rules[]` (typed), `port_security`, `role` ACTIVE/STANDBY, `admin_up` | `port_gen` | records the expectation; binds if plugged (7.7); older `binding_gen` `ESTALE` |
| `UpdatePortPolicy` | `port_id`, `port_gen`, policy | `port_gen` | one transaction replacing the port's anchors and static entries |
| `UpdateRemoteGroup` | `group_id`, `prefixes[]` | - | tables in every stack using it |
| `UnbindPort` | `port_id`, `port_gen` | - | member removed, static entries removed, anchors flushed, tap back to Q (`IFNIOC_VRECLAIM` from the Q-homed owning descriptor with S's vnet descriptor, 3.5, N1) |
| `Snapshot` | - | networks and ports | resync |
| `Watch` | - | `PortPlugged`, `PortUnplugged`, `PortDataOpened`, `PortDataClosed`, `PortFailed{errno}`, `NetworkFailed`, `Reconciled` | |

**Role compute** (nova-compute's launched main process; os-vif runs there):

| Method | Request | Reply | Effect |
|---|---|---|---|
| `PlugPort` | `port_id`, `instance_uuid`, `mac`, `migration` NONE/DEST | `plug_gen`, `devname` | quarantined tap (7.7); binds if expected |
| `UnplugPort` | `port_id`, `plug_gen` | - | unbind, destroy the tap; a held data descriptor hangs up (6.1) |
| `GetPort` | `request_id`, `port_id` | state, `plug_gen`, `binding_gen`, `port_gen`, error | `QUARANTINED` means plugged but not yet a committed bridge member; `BOUND` means policy is committed and the port is a member; `FAILED` carries a positive errno. Unknown ports return `ENOENT`. |

**Role hypervisor** (libvirtd's launched main process):

| Method | Request | Reply | Effect |
|---|---|---|---|
| `OpenPortData` | `instance_uuid`, `port_id`, `plug_gen` | the tap data descriptor | the triple must match a current plug (`ESTALE` for an old `plug_gen`, `ENOENT` unknown); minted on demand from the operational descriptor's `IFNR_DATA`; `EBUSY` while a previous one is open |

The data descriptor: `CAP_READ|CAP_WRITE|CAP_EVENT|CAP_IOCTL|CAP_FSTAT`,
the 6.1 ioctl list, `CAP_XFER_ONCE`, close-on-exec unlocked (inherited by
bhyve). libvirt gets `instance_uuid`, `port_id` and `plug_gen` from Nova's
domain XML metadata (OS2/OS3), never from the tap name.

**`NetworkStack`** (label policy `stack = true`; any process of the label,
no fabric role involved):

| Method | Request | Reply |
|---|---|---|
| `CreateStack` | rights wanted, subset of `VNR_INFO|ENTER|SOCKET|IFOPEN|IFMINT|IFCREATE_BASIC|PF|DERIVE` (never `VNR_SYSCTL` or `VNR_IFCREATE`, M2), `epair` bool | owning vnet descriptor; with `epair`, owning `a` (host side, `INFO|FLAGS|MTU|DERIVE`) and `b` minted in the stack (`INFO|FLAGS|MTU|ADDR`) |

**How `a` is made (rev 1.2, N3).** From capability mode the fabric cannot
create in the host stack except under a delivered parent. The administrator
lists a **stack uplink bridge** (`fabric.stack_bridge`, delivered through
`interfaces` with `INFO|MEMBERS|SPAWN|DERIVE`; it states where client stacks
attach in the host, as `flat_bridge` does for FLAT). `CreateStack` with
`epair`: `vnet_create`; `ifnet_create_child(stack_bridge, "epair")`
(owning `a`, joined to the stack bridge as a **private** port,
`IFNET_BRM_PRIVATE`, so client stacks cannot reach each other through the
bridge unless the administrator changes it; rev 1.3 P4; fabric credential,
child allowlist); the fabric keeps a `vnet_open(S, VNR_INFO)` descriptor and
counts the stack against the label's `stack_max` (`EAGAIN` over it, P3);
`b` by `ifnet_derive(a, PEER)`; `IFNIOC_VMOVE(b, S)`; `ifnet_derive_at(b, S,
INFO|FLAGS|MTU|ADDR)`; then the owning `a` file itself is narrowed with
`IFNIOC_LIMIT` to `INFO|FLAGS|MTU|DERIVE` and passed (`CHAN_MOVE`), the
fabric keeping no copy, so the client's last close destroys the pair.
Without a configured `stack_bridge`,
`epair` is `EOPNOTSUPP` (the client can still build interfaces inside its
stack with `VNR_IFCREATE_BASIC`). Pin NB1-10. **Functional limit (rev 1.9, FC2-M2):** on interfaces the client creates itself through `ifnet_create_at` (grant form (iii), 7.4), it may request only rights whose privileges are in the `VNR_IFCREATE` row (`INFO|FLAGS|MTU|JOIN|DERIVE|DESTROY`, owning or not). `IFNR_ADDR`, `IFNR_CONFIG` and `IFNR_HW` stay `EPERM` there; addresses go on the fabric-made `b`, whose `ADDR` right the fabric minted. `ifnet_open_at` grants no privileged right, so a client cannot destroy or reconfigure an interface it did not create.

BSDNetwork keeps nothing. `VNR_ENTER` is useful only after NS6.

**`NetworkPf.OpenStackPf`** (label policy `pf_stack = true`, H7; issuance
counted per session, at most `pf_stack_per_session`, then `EAGAIN`; the
kernel's `net.pf.bound_units_max` bounds what the stack holds, N4; only for a
stack the label holds live, else `EPERM`, P3): the request
carries the client's vnet descriptor (a handle; it must be a vnet descriptor
narrowed to exactly `VNR_PF`, else `EINVAL`) and a scope. The PF worker
performs 5.1 steps 1-4 and returns the bound descriptor; it never holds
anything but a `VNR_PF`-only handle.

### 7.7 Network and port build

**Quarantine stack Q.** One network-only stack, owning, kept by main: new
taps live here. No bridge, no uplink; pf `block all`.

**`EnsureNetwork` (VNET):**
1. `vnet_create(-1, VNR_ALL & ~VNR_ENTER, ...)`: stack S, owning.
2. `VNIOC_SYSCTL` in S: `net.link.bridge.pfil_member=1`,
   `net.link.bridge.pfil_bridge=0`, `net.link.bridge.pfil_onlyip=1`,
   `net.link.bridge.pfil_member_l2=1` (OC-1 item 1), `net.inet.ip.forwarding=0`,
   `net.inet6.ip6.forwarding=0`, `net.inet6.ip6.accept_rtadv=0`.
3. `ifnet_create_at(S, "bridge", owning)`: bridge B, MTU;
   `IFNIOC_BRIDGE_VLANFILTER(B, 1)` before any member (rev 1.2, N7: every
   member, uplink and taps, untagged-only with PVID 1, so a tagged frame from
   a VM is dropped at its member and never leaves a FLAT uplink with a
   VM-chosen VID); up.
4. Uplink (H3): VLAN: `ifnet_create_child(physnet_if, "vlan", {seg_id})`
   (owning, in the host stack, tag checked against the delivered range);
   `IFNIOC_VMOVE(vlan, S)`; `ifnet_derive_at(vlan, S)`;
   `IFNIOC_BRIDGE_ADD(B, vlan')` with learning. FLAT:
   `ifnet_create_child(flat_bridge, "epair")` (owning `a`, joined to the host
   bridge); `b` by `ifnet_derive(PEER)`, moved to S, derived there, added to
   B. LOCAL: none.
5. pf: the fabric opens `/dev/pf` read-only through BSDFilesystem, binds it
   to S with `PFS_READ|RULES|TABLES|STATES|CONTROL`, commits the base
   ruleset (IP `block all` on members, `anchor "port/*"`; ether
   `block in` on members except the uplink, `anchor "port/*"`), `DIOCSTART`,
   and closes the descriptor (5.3).
6. State recorded. On any failure every descriptor made so far is destroyed
   in reverse order through the pool; nothing is left behind.

**`PlugPort`:** `ifnet_create_at(Q, "tap", rights, IFNET_F_OWNING |
IFNET_F_NOPATHOPEN)`; renamed `tap` + 11 hex digits of the port id (unique in
Q and S, else `EEXIST`); no data descriptor yet (L8). Bind if expected.

**Bind (H1):**
1. `IFNIOC_VMOVE(tap, S)` with the Q-homed owning descriptor and S's vnet
   descriptor (allowed: S is under the same owner as Q, 3.5, N1);
   `ifnet_derive_at(tap, S)` (ancestry by owner, 2.2); MTU.
2. One pf transaction (open, bind, commit, close): IP anchor `port/<id>`
   (default block in/out on the tap; pass per security rule; source
   anti-spoof from `{fixed_ips, allowed_pairs, fe80::/64 from mac}`; block
   DHCP server and RA from the port); ether anchor `port/<id>` (`block in`
   unless `ether from {mac, allowed-pair macs}`; ethertypes IPv4, IPv6, ARP,
   REVARP only (`pfil_onlyip=1` drops the rest); with `ARP_SPA`, ARP and
   REVARP only with `arp-spa` in the port's IPv4 set; REVARP from the port MAC
   passes for the migration announce (M8)); per-port tables.
   `port_security = false`: pass all on that tap, explicitly, and the member
   learns.
3. Only after the commit: `IFNIOC_BRIDGE_ADD(B, tap', DISCOVER)` (no
   learning), then `IFNIOC_BRIDGE_SADDR(B, tap', mac, vlan 1)` and one per
   allowed-pair MAC, all at the bridge's PVID 1 (P1).
4. State and `Watch`.

Invariant: a tap is never a member before its anchors are committed; its MAC
entries are static; a frame it sends is filtered (OC-1 item 1) before any
learning. A failed step leaves the tap in S, not a member, `FAILED`.

**Unplug:** `IFNIOC_BRIDGE_DADDR` for its entries, `IFNIOC_BRIDGE_DEL`,
anchor flush, destroy (data descriptor hangs up).

### 7.8 What BSDNetwork holds and hands out; state

| Held (main, as keeper) | Handed out |
|---|---|
| Owning vnet descriptors of Q and every tenant stack | libvirtd: a tap data descriptor per `OpenPortData`, `XFER_ONCE` |
| Owning bridge, tap, vlan, epair descriptors | `NetworkStack` client: its own owning vnet and epair descriptors |
| The SwitchBoard-delivered host interface descriptors | `pf_stack` client: its stack's bound, scoped pf descriptor |
| (no pf descriptor between transactions, 5.3) | agent and compute: typed results only |

The fabric worker sends each owning descriptor it creates to main with a
slot id (`CHAN_MOVE`) and keeps derived operational descriptors itself. State
in libmapstate under `fabric.state` (through BSDFilesystem): networks, ports,
generations, slot ids, the journal, the boot id. Identity after restart from
`IFNIOC_INFO`/`VNIOC_INFO`, never names.

### 7.9 Failure and restart

| Event | Behaviour |
|---|---|
| Fabric worker crash | Main closes fabric sessions (`ECONNRESET`), gets a new worker from the spawner, hands it the kept set; the worker reconciles slots against state (descriptor without state: destroyed; state without descriptor: `FAILED`), emits `Reconciled`. Clients retry with the same `request_id`. No VM loses its port. |
| BSDNetwork unit crash | Kept descriptors close (every tenant object destroyed; data descriptors hang up, 6.1, so the exit does not block); restart finds this boot's state without descriptors, marks ports `FAILED`. Agent resyncs; Nova hard-reboots affected instances. Survival needs Q3. |
| Agent, nova-compute, libvirtd crash | Fabric unchanged; the restarted launched main process is a new uniqueid with a fresh journal and re-reads state (`Snapshot`, `GetPort`). bhyve keeps its data descriptor. |
| SwitchBoard crash | Reboot (owner rule); boot id differs, state discarded; Nova re-plugs at boot. |
| pf commit failure | Port not a member, `FAILED`. |
| securelevel ≥ 2 at start | Fabric unavailable (features empty, methods `EPERM`). |
| Physnet missing | Its networks `ENXIO`. |

Each request's audit token (stamp) goes into the audit record and `Watch`
events.

### 7.10 Owner coordination point OC-2: `usr.sbin/BSDNetwork`

Drafts: `bsdnetwork_probes.h` (adds `BSDNETWORK_CONNECT_DONE_ENABLED()`) and
`networkcmp.c` (guards the connect-done probe's formatting,
`connect_common`, `:1153-1158`). Not built on. Needed, against
`acd963c3153`:

1. `networkcmp.c` `main()` (`:1790-2010`): spawner and fabric worker forked
   before `service_provider_protect()`; six listeners (`listener_names[]`,
   the expected-name chain); admission and hand-off for the two endpoints
   (role table and `SERVICE_IDENTITY_F_LAUNCH_MAIN` check); keeper table and
   control channel on the kqueue.
2. `bsdnetwork_probes.h` and `bsdnetwork_provider.d`: probes
   `fabric-op-start`, `fabric-op-done`, `fabric-reconcile`, `stack-create`,
   `pf-stack`, each with an `_ENABLED()` form (the draft's pattern).

The connect path is untouched by this design; merge note as usual.

### 7.11 libvirtd and the fabric under C2

| libvirtd (root for vmm) | BSDNetwork fabric |
|---|---|
| Runs bhyve, memory, nmdm, vmm | Creates, configures, destroys every network object |
| No tap creation: `<interface type='ethernet'>` with `managed='no'` | Tap in quarantine, moved, bound, owned |
| `OpenPortData(instance_uuid, port_id, plug_gen)`, passes `tapfd:<n>` | Mints the data descriptor on demand |
| Launches bhyve with **no fabric route**: `cap_process(SET_NONE)` before exec (S4b's "bhyve units call CLEAR before exec", `channel-ipc-promotion.md` 5.6.5), so bhyve cannot look up `system.Network.Fabric` at all (H9, OS3) | |

## 8. The OpenStack side (ports; handoff to the OpenStack agent)

The ports checkout belongs to the OpenStack agent; this is the contract.

### 8.1 Neutron: ML2 mechanism driver and agent

- **Mechanism driver** `networking-5bsd`: `SimpleAgentMechanismDriverBase`
  subclass, `agent_type = "5BSD fabric agent"`, `vif_type = "bsd_tap"`,
  network types `flat`, `vlan`, `local`. `bind_port` binds only when the
  host's agent is alive and admin-up and reports the needed features
  (`VLAN`/`FLAT`; `MAC_SPOOF` and `ARP_SPA` when port security is on) and the
  physnet; otherwise the port stays unbound.
  `vif_details = {"port_filter": true, "bsd_fabric_version": 1}`.
- **Agent** `neutron-5bsd-agent`, a SwitchBoard unit whose launched main
  process holds role `agent` (7.5); it must not fork helpers that need the
  role (they would get none), and **it runs in the foreground** under
  SwitchBoard: a daemonizing fork would make the serving process a child of
  the launched main process, with no role (rev 1.2 N9; the same holds for
  nova-compute and libvirtd, 8.3). `report_state` with physnets and features;
  bindings from `port_update` and from `Watch`; details through
  `get_devices_details_list_and_failed_devices` and
  `security_group_info_for_devices`, compiled into typed rules; then
  `EnsureNetwork` and `BindPort`; `update_device_up` only when the port is
  `FORWARDING` (or `BOUND_STANDBY` for an inactive binding);
  `update_device_down` on unbind or failure; full resync on start and on
  `Reconciled`. No device polling.
- Fencing: `binding_gen` is the port's `revision_number` with its binding
  host; older generations are `ESTALE` in the fabric. Server-side acceptance
  of stale completions remains the ports-side item (R12).

### 8.2 Neutron plug event

Nova's libvirt driver waits for `network-vif-plugged` for `virt_type=bhyve`
(today kvm/qemu only, `_create_guest_with_network`); live migration uses
`[compute] live_migration_wait_for_vif_plug = True`.

### 8.3 VIF type, os-vif plugin, Nova and libvirt

- VIF type `bsd_tap`; os-vif `VIFBsdTap(VIFBase)` (`vif_name` = `devname`,
  `mac`); plugin `vif_plug_bsd`: `plug()` `PlugPort` (DEST in
  `pre_live_migration`), stores `devname` and `plug_gen` on the VIF;
  `unplug()` `UnplugPort`. Client: a Python binding of `libnetworkcmp`'s
  fabric calls (ports package).
- Nova: `nova_to_osvif_vif` maps `bsd_tap`; libvirt XML for bhyve:
  `<interface type='ethernet'><mac/><target dev='{devname}' managed='no'/>
  <model type='virtio'/></interface>` plus a namespaced metadata element
  carrying `port_id` and `plug_gen` (the instance UUID is the domain UUID),
  which OS3's libvirt reads for `OpenPortData`.
- libvirt (OS3): `OpenPortData` with that triple, `tapfd:<n>` by
  `virCommandPassFD`, bhyve launched after `cap_process(SET_NONE)`;
  migration callbacks as 5BSD-NOVA-BHYVE.md plans, `OpenPortData` in Prepare.
- **Foreground (rev 1.2, N9).** libvirtd (with `virtbhyved`), nova-compute and
  `neutron-5bsd-agent` run in the foreground as SwitchBoard units: the rc.d
  scripts the ports ship must not daemonize (no `daemon(8)`, no `--daemon`,
  no fork-and-exit), because a role belongs only to the unit's launched main
  process (7.5).

### 8.4 Live migration sequence (M8)

Shared instance storage required; multiple port bindings used.

| Step | Source | Destination | Neutron / fabric |
|---|---|---|---|
| 1 | Nova checks; conductor picks the destination | | |
| 2 | | inactive binding for the destination | dest agent `EnsureNetwork`, `BindPort(STANDBY)` |
| 3 | | `pre_live_migration`: `PlugPort(DEST)` | dest tap bound, anchors committed, member, static MACs; dest agent `update_device_up`; Nova waits for `network-vif-plugged` |
| 4 | | libvirt Prepare: `OpenPortData`, `bhyve -R <fd>` with `tapfd:<n>`, fenced | guest not running, sends nothing |
| 5 | libvirt Perform: `bhyve migrate fd=` | guest resumes at release | |
| 6 | | **announce (BV1)**: if the guest negotiated `VIRTIO_NET_F_GUEST_ANNOUNCE`, bhyve sets `VIRTIO_NET_S_ANNOUNCE` and raises a configuration interrupt, so the guest sends GARP/NA for all its addresses and VLANs (allowed-pair MACs included); otherwise bhyve sends RARP frames with the virtio MAC (QEMU's model) | the port policy passes GARP (ARP from the port's MAC and IPs) and REVARP from the port's MAC (7.7) |
| 7 | `post_live_migration`: dest binding activated; source `UnplugPort` after the source bhyve exited | dest agent `BindPort(ACTIVE)` | source agent `UnbindPort`; source tap destroyed |
| R | Rollback before commit: source untouched | `UnplugPort` on dest; inactive binding deleted | dest agent `UnbindPort` |

## 9. Model A: a process in its own stack (slice NS6, after NB2)

### 9.1 The network prison

`struct ucred` gains `struct prison *cr_netprison` in `cr_pspare2[1]`
(`ucred.h:95`).
1. NULL or a `PR_NETONLY` prison strictly below `cr_prison`; written only by
   `vnet_enter` (set) and `do_jail_attach` (`kern_jail.c:3323`, cleared).
   `cred_stack()` (2.2) sets it NULL (a stack object's credential is jailed
   in the stack itself).
2. `crcopy()` holds it beside `cr_prison` (`kern_prot.c:3099`); `crfree()`
   frees it (`:3069-3070`).
3. `cred_netprison(cr)`: `cr_netprison` or `cr_prison`; `CRED_TO_VNET(cr)`
   becomes `cred_netprison(cr)->pr_vnet` (`vnet.h:247`).

### 9.2 `vnet_enter(vfd)` (L6)

```c
int vnet_enter(int vfd);	/* 1047, AUE_VNET_ENTER 43999, STD|CAPENABLED */
```

1. `fget(vfd, CAP_IOCTL)`; `EBADF`, `ENOTCAPABLE`; not a vnet descriptor
   `EINVAL`; `VNR_ENTER` `ENOTCAPABLE`.
2. Under one `sx_slock(&allprison_lock)`, as `jail_socket_check_jail`: the
   prison `PR_NETONLY` (`EINVAL`), alive (`ENOENT`), a strict descendant of
   `cr_prison` (`EPERM`), `dqres_jail_socket_check(pr, td)`,
   `mac_prison_check_attach(td->td_ucred, pr)`.
3. `p_fibnum` exists in the target (`EINVAL`), as `rtables_check_proc_fib`.
4. **No new privileges (H6).** If `priv_check(td, PRIV_NET_VNET)` fails on the
   credential before the change, the process gets no-new-privileges
   (`PROC_NO_NEW_PRIVS_CTL` semantics: `P2_NO_NEW_PRIVS`, inherited, one-way).
5. Credential change as `setuid(2)`: `crcopysafe`, `cr_netprison = pr`,
   `proc_set_cred`.

Why no-new-privileges and not "ignore set-id bits while entered": it is an
existing, documented, inherited, one-way FreeBSD mechanism that already
covers every privilege-gaining exec (set-id bits, MAC transitions, 5BSD
authority-only set-id execs under launch grants) through one test in
`do_execve`; it stays in force after a later `jail_attach` clears the network
prison, so a process cannot enter, leave and then exec set-id with state it
prepared; and it needs no new exec code. A privileged enterer (who could
build such a network anyway) keeps set-id behaviour.

### 9.3 What entering changes and keeps

| Changes (follows `cr_netprison`) | Keeps (follows `cr_prison`) |
|---|---|
| Stack of new sockets, `CTLFLAG_VNET` sysctls, interface names, routes, `net.fibs`, netlink, bpf attach, cloned tun/tap stack, `/dev/pf` binding at open | `jailed()`, non-network privilege, visibility, hostname, securelevel, SysV IPC, root and devfs, cpuset, rdom, coalition, dq attachment and binding, OES subject jail, MAC label, RACCT, audit token jid |
| `jailed_without_vnet()`, address checks, `prison_flag()` IP flags (through `prison_net_flag`): the network prison's (a vnet owner: unrestricted) | pf `jail` rule matching, jail tree operations |
| Network privilege branch of `prison_priv_check_impl`: the network prison's `PR_VNET`; so a jailed root that entered administers that stack, and the jail's `allow.raw_sockets` and `allow.reserved_ports` do not bind there (H5) | Privilege of an unjailed process; set-id after an unprivileged enter is off (9.2) |

Root containment is not provided (host root stays host root), and privilege
cannot be gained through an entered stack (9.2). For a jailed root, entering
removes the jail's address and allow restrictions only toward networks a
holder with authority over the parent chose to connect.

Refused while `cr_netprison != NULL` (`EOPNOTSUPP`): kldload/kldunload
(`kern_linker.c:1308`, `:1404`; a module's handlers would run in a stack that
may be destroyed, and `device_attach` asserts vnet0, `subr_bus.c:2642`); NFS
client mounts and `nfssvc(2)` (nfsd, nfsuserd, rpc.tlsclntd/servd paths).

### 9.4 The audit (H5)

**Method.** `git grep -n -E '(CRED_TO_VNET|TD_TO_VNET|P_TO_VNET|cr_prison|jailed_without_vnet|prison_flag\(|prison_allow\(|jailed\()' acd963c3153 -- sys`,
restricted to files under `sys/net*`, `sys/netinet*`, `sys/netlink`,
`sys/netpfil`, `sys/netgraph`, `sys/fs/nfs*`, `sys/nfs`, `sys/nlm`, `sys/rpc`,
`sys/compat/linux*`, `sys/dev`, `sys/kern`, `sys/ofed`, `sys/contrib`; every
hit classified: **S** selects or checks the stack (moves to the network
prison or follows the macro), **J** names the jail (stays), **R** refused
while entered. The NS6 implementer reruns the grep at the implementation tip
and adds any new hit to this table before coding.

| Sites | Class | Decision |
|---|---|---|
| `vnet.h:247-249` | S | `cred_netprison` |
| `kern_jail.c` `jailed_without_vnet` (`:4502`), `prison_check_af` (`:4316`), `prison_if` (`:4377`), network branch of `prison_priv_check_impl` (`:4884`) | S | network prison |
| `prison_flag()` (`kern_jail.c:3624`) for `PR_IP4`/`PR_IP6` at `in_pcb.c:1374`, `:1415`, `:1476`, `:2263`, `:2468`, `:2686`; `in6_pcb.c:962`, `:1153` | S | new `prison_net_flag(cred, f)` reading the network prison |
| `in_jail.c:119`, `:156`, `:217`, `:266`, `:318`; `in6_jail.c:114`, `:151`, `:209`, `:256`, `:308` | S | network prison |
| `in_pcb.c:426`, `:2153-2154`, `:2172-2173`, `:2264`, `:2414`, `:2470`; `in6_pcb.c:790-791`, `:810-811`, `:963`, `:1107`, `:1156` | S | network prison |
| `raw_ip.c:279`, `:303`, `raw_ip6.c:233`, `tcp_fastopen.c:1186`, `tcp_hostcache.c:685`, `:768`, `route_rtentry.c:210`, `netlink_domain.c:404` | S | via `jailed_without_vnet` |
| `raw_ip.c:453` `jailed(inp->inp_cred)` (HDRINCL with `INADDR_ANY`) | S | `jailed_without_vnet` |
| `icmp6.c:699`, `in6_ifattach.c:129`, `:699` | S/J | the vnet test moves; the interface id seed (`get_rand_ifid()`) keeps the jail's hostname; node information names the prison that owns the stack (`icmp6.c:694`), so it is empty for a network-only prison (NS6-14) |
| `kern_sysctl.c:2417` (`PRIV_SYSCTL_WRITEJAIL` for a vnet-owning prison) | S | network prison; `:2603` `CURVNET_SET(TD_TO_VNET(td))` follows the macro |
| `if.c:1158`, `:1173`, `:1178`, `:1230`, `:1247`, `:3089`, `:3098` | S | follow the macro; jid lookups relative to the network prison (no children: `ENOENT`) |
| `if_desc.c:698` | J | unchanged (`cr_prison` ancestry) |
| `if_desc.c:777`, `:876`, `:1031`, `:1101`; `if_tuntap.c:605`, `:1240`; `bpf.c:1181`; `pfil.c:578`; `route_tables.c:160`, `:198`; `uipc_socket.c:1154`; `sys_channel.c:2112` (per-vnet `somaxconn`) | S | follow the macro |
| `pf_freebsd.c:1360` | S | network prison |
| `pf_freebsd.c:1374` | S | follows the macro |
| `pf_freebsd.c:1413`, `:1418`, `:1631-1633`; `openbsd_compat.h:919`, `:1348`; `pf_jail.c:58`, `:95` | J | unchanged |
| `uipc_socket.c:1344-1345` (log text); `uipc_syscalls.c:304-305`, `:388-391` | J | unchanged |
| `netdump_client.c:449` | S | follows (non-default vnet refused already) |
| `linux_if.c:147`, `:265`; `linux_ioctl.c:2557`; `linsysfs_net.c:94-305`; `linprocfs.c:2001`, `:2074`, `:3598`; `netmap_freebsd.c:1498`; `if_wtap_module.c:78`, `wtap/plugins/visibility.c:173`; `ng_hci_virt.c:526`, `:760`, `:853`; `krping.c:1986`, `:2165`; `ib_ucma.c:490` | S | follow the stack |
| `mac_capability_system.c:1602` (gated sysctl perform) | S | follows: a gated sysctl by an entered process reaches its stack's `CTLFLAG_VNET` OIDs |
| `kern_linker.c:1308`, `:1404`; `subr_bus.c:2642-2644` | R | kldload/unload `EOPNOTSUPP` while entered |
| `nfs_clvfsops.c:537`, `:1634`; `nfs_clport.c:1257`; `nfs_commonkrpc.c:609`, `:890`; `nfs_commonport.c:439`; `nfs_commonsubs.c:1373`, `:3656`, `:3823`, `:3928`, `:4049`; `nfs_fha_new.c:554`, `:616`, `:653`; `nfs_nfsdkrpc.c:145`, `:559`; `nfs_nfsdport.c:4964`, `:5072`; `nlm_prot_impl.c:1732`; `rpc/clnt_bck.c:464`, `clnt_dg.c:752`, `clnt_vc.c:565`, `rpcsec_gss/svc_rpcsec_gss.c:1410`, `rpcsec_tls/rpctls_impl.c:162`, `:461` | R | NFS mounts and `nfssvc(2)` `EOPNOTSUPP` while entered; the kernel RPC paths are then reached only from vnet0 or full jails, as today |
| `bootp_subr.c:1576`, `nfs_diskless.c:242` | - | boot, vnet0 |
| `prison_allow()` callers in the network privilege path | S | do not bind in an entered stack (9.3), pinned |

## 10. Test environment (L10)

The unprivileged functional guests use QEMU TCG. bhyve's AMD backend needs
SVM with nested paging **and NRIP save** (`svm.c`); the current TCG route has
not satisfied that gate. This is distinct from 5BSD's hardware-backed nested
SVM support: `hw.vmm.svm.nested=1` permits it, and the VMM client must enable
`VM_CAP_NESTED_SVM` per vCPU (`bhyve -o x86.nested_svm=true`). The host reports
that tunable as 1. The maintained `tools/test/bhyve-hosttest` route has a
prepared matching-generation nested image, but actual root-only nested
qualification has not run from this uid-1001 session. Do not treat the TCG
limitation as absence of nested virtualization in 5BSD bhyve.

| Part | In TCG guests | How |
|---|---|---|
| NS0-NS6 kernel slices | yes | vnet jails, network-only stacks, epairs, bridges, vlans, pf with traffic, data descriptors driven by a test program, WITNESS |
| bhyve `tapfd:` | parse and descriptor checks | boot needs vmm |
| Fabric (NB1) | yes, no VMs | test clients per role (launched as units so they are launched mains); fake VMs on data descriptors; security rules, MAC/ARP spoofing with OC-1; reconcile |
| Migration choreography (NB2) | yes, no bhyve | two TCG guests on a QEMU socket network, fake VM handover, announce frames, rollback |
| bhyve migration protocol | existing in-process tests | libvirt callbacks against a bhyve stub |
| Neutron, Nova | unit tests; functional with Nova's fake driver and the real fabric | |
| bhyve boot by nova-compute; two-node live migration | **no known in-guest route** | hardware |

Gates, in order:
1. **T0** (probe, no change): a TCG guest with `-cpu EPYC,+svm,+npt,+nrip-save`;
   record whether QEMU drops `nrip-save` with a warning, whether `vmm`
   attaches, and whether a minimal guest boots.
2. **Single-host gate** (one physical amd64 host with VT-x or AMD-V, not the
   build host): two bhyve instances on one machine, two taps in two tenant
   stacks, a live migration between them. Exercises `tapfd:`, BV1, DEST plug,
   fencing and unplug ordering before two-host hardware exists.
3. **Two-host gate**: two physical hosts and a switch: nova-compute on both,
   a real live migration.

## 11. Invariants

1. A stack object's credential is jailed in that stack's prison, which is
   the source credential's prison or a descendant (2.2).
2. A network-only prison is never a process's `cr_prison` and has no
   children; it is removed by its owning descriptor or with an ancestor.
3. Entering (NS6) changes nothing outside the network and never enables a
   privilege gain for an unprivileged enterer.
4. A descriptor minted into another stack carries its source's identity, never
   the holder's; rights rechecked; `IFNR_DRIVER` never crosses.
5. Membership requests resolve no name; both descriptors need their right;
   both interfaces are checked alive and in one stack under the detach sx and
   the driver lock; no member joins a dying container.
6. A scoped pf descriptor reaches one stack, its classes only, and queues no
   cross-stack work; a bound descriptor is produced by its opener.
7. A data descriptor reaches only its tap's frames, never blocks a destroy;
   a descriptor-only tap cannot be opened by path.
8. No fabric port is a member before its policy is committed; its MACs are
   static; its frames are filtered before learning (with OC-1).
9. Uplink VLAN tags lie in the delivered range, and no tenant member
   forwards a tagged frame (VLAN filtering, N7).
10a. A child made by `ifnet_create_child` carries its caller's credential and
   only the child allowlist; a delivered parent's credential is never lent
   (N2).
10b. Cross-stack moves and mints stay inside one owner's subtree, network-only
   prisons being transparent (`prison_owner`, N1).
10. A fabric role is held only by a configured unit's launched main process.
11. BSDNetwork's gate privileges are exercised only by its fabric worker and
    through descriptors the fabric minted (M2).

## 12. Locking and lifetime

- `allprison_lock` never with `ifnet_detach_sxlock`. `ifnet_detach_sxlock`
  (shared for membership and derive-at, exclusive for destroy and moves)
  before `BRIDGE_LOCK`, `VLAN_XLOCK`, `LAGG_XLOCK`, `IFNET_WLOCK`,
  `ifdesc_mtx`. The membership sx is taken in `if_desc.c`.
- Softc dying flags written and read under the driver lock.
- Data descriptors: `tun_datadescs` under `TUN_LOCK`; per-call busy; destroy
  hangs up before waiting.
- pf: the bind state machine, scope published with release order.
- Stack lifetime: every credential referencing the prison keeps its vnet;
  loaned interfaces return at the last reference.

## 13. Slices with literal handoffs

Order (M9): NS0 → NS1 → NS2 → (NS3, NS4, NS5; NS3's bridge part after OC-1)
→ SB1 (after the FSB slice landing G-1, and F-1.2) → NB0 → NB1 → NB2 + BV1;
rev 1.4/1.5: GP2 (`global-privileges-slices.md`, `NOPRIVS` as a
credential property and netlink sender capture) before CP1; CP1 (with GP1
folded in, and rev 1.5's per-descriptor privilege set) after NS1 and GP2;
**GP4-OC part 1 (GP4-OC-1: the `NETWORK` token, `SYS_OP_ENTER`/`LEAVE`
and the mint and use grants) after CP1, then NB1** (rev 1.5, review H3;
split in rev 1.6: 7.4's grant exists only inside a token operation or a
descriptor operation, so NB1 cannot land first). The chain is GP2 → CP1 →
GP4-OC-1 → NB1, with NS1 before CP1. GP4-OC part 2 (the other gates, as
`int/gp-gates` with GP4) is not on NB1's path.
OS1-OS3 once NB1's
wire is reviewed; T0 any time. NS6 (model A) after NB2; nothing in the
OpenStack path depends on it. Every kernel slice: `-Werror` GENERIC,
GENERIC-TEST, GENERIC-NODEBUG; LINT, LINT-NOINET, LINT-NOINET6, LINT-NOVIMAGE
compile; guests only through the fair slot queue, plane on and off;
process.md (code review, then evidence once, then an evidence check); the
implementer checklist; red kernels for every new pin; the network
provenance page updated. Owner drafts stay untouched; merges re-apply the
draft diff and verify it identical.

Proposed numbers (recheck at implementation): syscalls `vnet_create` 1041,
`vnet_open` 1042, `ifnet_create_at` 1043, `ifnet_open_at` 1044,
`ifnet_derive_at` 1045, `ifnet_create_child` 1046, `vnet_enter` 1047;
`AUE_*` 43993-43999; `DTYPE_VNET` 140, `KF_TYPE_VNET` 136; `CAP_JAIL_VNET`
= former `CAP_UNUSED1_44`; `'O'` requests 6-14 and 32-34; `DIOCBINDVNET`
`'D'` 236.

**Build frontend:** NS0-NS6, BV1 add no build input, staging, signing or
publication rule (recheck per slice). SB1 changes the capbundle schema and
NB1 the BSDNetwork bundle (`capabilities`, `interfaces`, endpoints, `nofile`,
mtree for `/var/db/bsdnetwork`): recheck `build-bsd`'s capbundle validation
and the BSDNetwork package. Reports distinguish bundle signing from verified
boot and name only the checks run.

### NS0 (tests only, dev)

"Add `tests/sys/net/netstack/ns0_pins_test.c`, each case in its own vnet
jails. Pin `acd963c3153`: NS0-1 a non-vnet jail's `open("/dev/pf")` is
`EPERM`; NS0-2 a jailed `SIOCSIFVNET` resolves the jid in its own prison;
NS0-3 a non-vnet jail's IPv4 restriction refuses a foreign bind; NS0-4
`jail_socket` netlink `RTM_NEWROUTE` succeeds for host root, `EPERM` for
nobody; NS0-5 `bridge addm` by name: `IFT_LOOP` `EINVAL`, member of another
bridge `EBUSY`, second member's MTU changed; NS0-6 `SIOCSETVLAN` from inside
a jail on a moved vlan `EPERM`; NS0-7 `SIOCSLAGGPORT`/`DELPORT`; NS0-8 a
second `open("/dev/tapN")` `EBUSY`; NS0-9 `DIOCBINDJAIL` filters only the
bound stack, second bind `EBUSY`; **NS0-10 (H1)** with `pfil_member=1` and
an ether rule `block in on <member>`, a bridged IPv4 frame **and** an ARP
frame from that member both pass (an ether rule on a member is not evaluated
for any bridged input frame, `if_bridge.c:3989-3998`,
`if_ethersubr.c:621-623`; flips with OC-1 item 1); **NS0-11 (H1)** with
`pfil_onlyip=0` a non-IP ethertype from a member passes; NS0-12 a frame from a
member with a forged source MAC whose IP is dropped by an IP rule still makes
the bridge learn that MAC on the member (`ifconfig bridge addr`), and
unicast for it then goes to that member (flips with learning off and static
entries). Mark each kept or flipped by NS1-NS5 and OC-1. Run on dev GENERIC
and GENERIC-TEST, plane on and off."

### NS1 (kernel: network-only prisons and the vnet descriptor)

"Implement section 2: `PR_NETONLY`, `netonly`, the refusals and removal
convergence of 2.1; `cred_stack()` in `kern_jail.c` with the owner-based
ancestry rule and `prison_owner()` (N1), and `CRED_FLAG_DESCMINT` per 2.2
rules 1-6. The parts in detail (rev 1.7, R3-M1: rule 1 also moves `sys_ifnet_create`'s `PRIV_NET_IFCREATE`/`PRIV_NET_IFDESTROY` checks (`if_desc.c:1090-1094`) and `vnet_create`'s `PRIV_NET_VNET` check from `td` onto the mint copy, at the same errno positions; NS2 does the same in `ifnet_create_at`/`ifnet_create_child`; pin NS1-16: root mints as before, a plain `capability` user is `EPERM` at the `PRIV_NET_IFCREATE` position, and an SDT probe shows the check ran on the mint copy, not `td_ucred`; the `capability`-user mint inside `SYS_OP_ENTER` is pinned by GP4-OC-1 OC-14).
- N8, P2: set after the mint checks, never for a `NOPRIVS` minter once
  CP1's query exists; with GP2 that query includes `CRED_FLAG_NOPRIVS`.
- Never on `jail_socket` sockets, with a `KASSERT` in `kern_jail_socket`.
- Never set by `cred_stack()` itself (rev 1.4 GA4).
- Rule 6 (rev 1.4 GA1/C3): never on an `IFNR_DRIVER` mint, and
  `IFDF_DRIVERMINT` set in `ifd_flags`. NS1 owns rule 6.
- Cleared unconditionally by `crcopy`.
- `KASSERT`s in `proc_set_cred` and `cred_update_thread`.

Also: 2.4 rule 5 (`req->cred` only for writes), `CURVNET_SET` (not a bare
`curvnet` store), and the N6 grep, whose result lists every `CTLFLAG_VNET`
handler that decides authority from `req->td` or writes global state. Each
listed handler is fixed or refused. `vnet_create` refuses a `PR_NETONLY` parent (P5);
`DTYPE_VNET` 140 in `sys/net/vnet_desc.c` and `<sys/vnet_desc.h>`; `VNR_*`;
`vnet_create` 1041, `vnet_open` 1042; `VNIOC_INFO/LIMIT/SYSCTL` with
`SCTL_VNETDESC` and `req->vnet`/`req->cred` in `kern_sysctl.c`;
`PRIV_NET_VNET` (priv.h 5BSD block, `PR_VNET` list); `CAP_JAIL_VNET`,
`CAP_ALL1` recomputed from the live tree (owner's `CAP_JAIL_SET` draft lines
untouched; `rights.4` outside the draft hunk); `kern_jail_socket` accepts a
vnet descriptor; kinfo/procstat `V`; `vnet_create.2`, `jail_socket.2`,
`jail.8`, `capsicum.4`, `sysctl.9`. Pins (`tests/sys/net/netstack/`): NS1-1
create, `jls` shows `netonly`, last close removes, dying while a socket lives,
a loaned epair returns at the last close; NS1-2 errno orders; NS1-3 attach
`EINVAL`, remove by jid `EPERM`, update `EPERM`; NS1-4 (M4) removing the
parent jail removes the stack, then the owning close does nothing more and
reports success; NS1-5 hang-up on removal (poll, kqueue); NS1-6 (N1)
`prison_owner()`: a vnet descriptor's credential homed in network-only stack
Q may re-home into sibling network-only stack S of the same owner; a target
outside the owner's subtree (another owner's network-only stack, the owner's
parent) is `EXDEV`; NS1-7 (H4) a
capability-mode nobody holder with `VNR_SYSCTL` writes
`net.link.bridge.pfil_member` in the stack (host value unchanged), a
non-VNET OID `EPERM` before its handler (SDT), a `CTLFLAG_SECURE` OID refused
at the stack's securelevel, read needs `VNR_INFO`, and (N6) a handler-level
probe shows `sysctl_root` ran under `CURVNET_SET` of the stack; before coding,
grep every `CTLFLAG_VNET` handler for `req->td` uses and privilege checks,
and record each as fixed (uses `req->cred` when `SCTL_VNETDESC` is set) or
left refused by rule 5's allowlist (no `CTLFLAG_VNETDESC`); rev 1.6, R2-M5. The default refusal replaces the owner draft's
`req->cred` branch in `bpf_stats_sysctl` (`net.bpf.stats` is refused; the
merge re-applies the draft and NS1 removes that hunk, noting it in the
merge record). **NS1-7b (rev 1.5, M6):** the same write through a
`VNR_SYSCTL` descriptor minted by a **capability-mode** process (a test
helper entering capability mode before `vnet_create`) succeeds. The red is
`sys_mac_system_check_sysctl` without the `SCTL_VNETDESC` branch (`EPERM`).
**NS1-7c (rev 1.5, M7):** a vnet-jailed root of jail J holding a `VNR_INFO`
descriptor of stack S reads `net.bpf.stats`: `EPERM`, while a bpf reader
runs in S. The red lets the handler check the caller (the read returns S's
pids). UPDATING entry for the `struct sysctl_req` KBI change;
NS1-15 (P5) `vnet_create` with a jail descriptor of a network-only prison is
`EINVAL`; NS1-16 (P2) a `jail_socket` socket's credential is unmarked, a
minted interface descriptor's is marked, and a `crcopy` of a marked
credential is unmarked (test-kernel sysctl reporting a descriptor's
`cr_flags`); NS1-8 rights narrowing and
`vnet_open` derive, never owning, DDR states and ceiling; NS1-9 `jail_socket`
with a vnet descriptor: socket in the stack, jailed in it, re-homed caller
identity; NS1-10 dq: an attached caller into an unbound stack `EPERM`;
NS1-11 (M4) a stack's allow bits: the default set its parent allows, a bit
raised in the parent does not reach it, one cleared there does; NS1-12
`VNR_IFCREATE_BASIC` refuses `tap`, `gif` (`ENOTCAPABLE`); NS1-14 the
non-network parameters are read by nothing a re-homed object reaches (a
hostname change in the parent is not visible through the stack: its own
hostname is empty).
Reds per rule (no ancestry check; `SCTL_VNETDESC` skipping `CTLFLAG_VNET`;
owning close on a dying prison double-removing). Pairs against dev on
`sys/net`, `sys/netinet`, `sys/netinet6`, `sys/netpfil/pf`,
`sys/kern/jaildesc*`, `sys/net/ifdesc`."

### NS2 (kernel: target-stack mint, parent-named creation)

"Implement section 3 in `if_desc.c`: 1043-1046, the common order with
ancestry (`EXDEV`), `cred_stack`, DDR items 7-8 (two-source only for
`ifnet_derive_at`), `sx_slock` check and link for derive-at; `IFNR_SPAWN`,
`ifnet_create_child` with the parent table, `IFNIOC_LIMIT_VLAN`, the
caller's credential and the child allowlist (N2), the sx dropped before any
undo (N10); `ifdesc_vjail` accepts vnet descriptors with `VNR_IFMOVE` and
tests the subtree of `prison_owner()` (N1); `ifnet.2`. Pins:
NS2-1 the supervisor sequence (vnet_create, epair, move b, derive-at, a
nobody capability-mode child configures b' and passes a packet to a) with no
name after setup; NS2-2 errno orders including `EXDEV` (M3: a source minted
by a vnet jail's root derived into a host child stack); NS2-3 interface not
in the target `ENXIO`, moved after install `ENXIO` until back; NS2-4 the
credential is the source minter's re-homed (a nobody-minted source cannot
mint `IFNR_ADDR`); NS2-5 `IFNR_DRIVER` `EINVAL`; NS2-6 Boundary and ceiling
from both sources; NS2-7 `ifnet_create_at` owning and `NOPATHOPEN`; NS2-8
test-kernel park in derive-at with a move: `ENXIO`; NS2-9 vnet descriptor
without `VNR_IFMOVE` `ENOTCAPABLE`; NS2-10 (H3) from capability mode,
`ifnet_create_child(nic, "vlan", tag)` inside the range works, outside it
`EPERM`, a narrowed range is inherited by a derived descriptor and cannot
widen; `ifnet_create_child(bridge, "epair")` joins `a`; other parent or
cloner `EINVAL`; **NS2-11 (N1)** the quarantine flow: a tap created with
`ifnet_create_at(Q, "tap")` is moved Q→S by `IFNIOC_VMOVE` from its Q-homed
owning descriptor, derived in S with `ifnet_derive_at`, used in S, and
returned S→Q by `IFNIOC_VRECLAIM`; **NS2-12 (N1)** a move or derive into a
network-only stack of another owner (a stack created by a vnet jail's root,
from a host-owned descriptor homed in a host-owned stack, and the reverse) is
`EPERM`/`EXDEV`; **NS2-13 (N2)** `ifnet_create_child` with `IFNR_ADDR`,
`IFNR_HW`, `IFNR_NAME`, `IFNR_SPAWN` or `IFNR_DRIVER` requested is `EINVAL`;
**NS2-14 (N2)** a child vlan's handlers run under the fabric credential: a
`SIOCSIFLLADDR` attempt through any route reachable with its rights is
refused, and an address add through a socket ioctl by name is `ECAPMODE`;
**NS2-15 (N10)** a failed configure in `ifnet_create_child` (test-kernel
fault point in the vlan body) destroys the new interface after dropping the
sx: no deadlock, WITNESS clean. Red tree `red/netstack-ns2-ischild`
(worktree under `/usr/obj`): `ifdesc_vjail` and the ancestry rule with the
plain `prison_ischild` test; NS2-11 must fail there. Reds for NS2-2 (no ancestry), NS2-3, NS2-8, NS2-10 (range
unchecked)."

### NS3 (kernel: membership by descriptor)

"Implement section 4. vlan and lagg first: `vlan_parent_p`, `lagg_port_p`,
name paths as wrappers taking the sx; `ifv_dying` and lagg `sc_dying` set
under the driver lock in `vlan_clone_destroy` and `lagg_clone_destroy` before
unconfigure/purge; `IFNR_MEMBERS`, `IFNR_JOIN`, `IFNIOC_VLAN_SET/CLEAR`
(range checked), `IFNIOC_LAGG_ADD/DEL`. **Do not edit `if_bridge.c` until the
coordinator confirms OC-1**; then `bridge_member_p` (add, delete, static
add/delete), bridge `sc_dying` (also tested by span add, N11),
`IFNIOC_BRIDGE_ADD/DEL/SADDR/DADDR` and `IFNIOC_BRIDGE_VLANFILTER` (N7). Pins:
NS3-1 add, use, delete by descriptors only, capability mode, nobody; NS3-2
each right missing; NS3-3 `EXDEV`, `ENXIO`; NS3-4 the name path's errnos
through the descriptor path; NS3-5 MTU and promiscuity changes and rollback;
NS3-6 vlan parent, home-stack rule; NS3-7 lagg; NS3-8 park in the helper
while the member is destroyed and moved by name: consistent result; NS3-9
WITNESS clean; **NS3-10 (H8)** park in the helper while the container
(bridge, lagg, vlan) is destroyed by name: the helper answers `ENXIO`, no
member points at the freed softc (memguard on the bridge softc), and the same
for the name path; NS3-11 (H1) a static entry for a MAC on member A is not
moved by a frame with that source MAC from member B (learning on or off); a
member added without learning learns nothing; **NS3-14 (P1)** on a bridge with
`IFNIOC_BRIDGE_VLANFILTER(1)` and two members A and B without learning, a
static entry for A's MAC installed with `iba_vlan` 0 lands at VLAN 1 and
unicast to A's MAC is delivered to A and not to B (B's capture sees nothing);
`iba_vlan` 7 (not in A's set) is `EINVAL`; red: the entry installed at VLAN 0
(B receives the flooded frame); NS3-12 (N11) span add on a
dying bridge `ENXIO`; NS3-13 (N7) after `IFNIOC_BRIDGE_VLANFILTER(1)`, a
member accepts untagged frames only (a tagged frame is dropped by
`bridge_vfilter_in`), and the request on a bridge with members is `EBUSY`.
Reds: no shared sx (NS3-8), no
dying flag (NS3-10), static entry moved (NS3-11)."

### NS4 (kernel: pf bound to a stack; ARP sender match)

"Implement section 5 in `pf_freebsd.c`, `pfvar.h` (5BSD block), `pf.4`: shared
fresh-state machine, scope table (all 78 commands, `DIOCUDPSTATECOND` in
`PFS_STATES`), write upgrade to `pfioctl` and `pf_eth_ioctl`, the per-prison
bound-unit count and `net.pf.bound_units_max` charged by both binds and
released in `pf_fbsd_dtor` (N4), jail-match
refusal; second commit `arp-spa` in `pf_ether.c`, `pfctl_ether.c`,
`pf.conf.5`. Pins: NS4-1 a read-only `/dev/pf` bound with `PFS_RULES` loads
IP and ether rules that act in that stack only; NS4-2 each class, out of
scope `EPERM`, never row; NS4-3 `VNR_PF` missing, stale or wrong descriptor,
dead stack; NS4-4 rebind `EBUSY` both ways; NS4-5 securelevel 2: rule commit
`EPERM`, the listed table address changes still pass; NS4-6 jail-match rule
refused when scoped; NS4-7 close with an open transaction rolls back; stack
removal with a bound descriptor; NS4-8 the bound descriptor passed to a
nobody capability-mode child keeps scope and its ioctl limit; NS4-9 (with
OC-1) `arp-spa` drops a spoofed ARP reply from a member and passes a correct
one; malformed ARP fails a pass rule; **NS4-10 (N4)** with
`net.pf.bound_units_max=2`, a third bind (either kind) to the same prison is
`EAGAIN` and leaves the descriptor fresh; closing one bound descriptor frees
a unit; unbound host descriptors are not charged. Reds NS4-1 (no upgrade),
NS4-2, NS4-6, NS4-10 (no charge)."

### NS5 (kernel and bhyve: tap/tun data descriptors)

"Implement section 6: tuntap KPI (per-call busy entered under `NET_EPOCH`,
`ifd_tun`/`ifd_hup` in the descriptor, `tun_datadescs`, hang-up and pointer
clearing in `tun_destroy` after its successful busy drain, the `tunread` loop's dying/hang-up
exit (N5), names looked up with `ifp->if_vnet`),
`IFNR_DATA`, `IFNET_DERIVE_DATA`, data fileops and `KF_IFNET_DATA`, `IFNET_F_NOPATHOPEN`
and `TUN_NOPATHOPEN`; bhyve `tapfd` backend entry and `bhyve.8`. Pins: NS5-1
frames both ways, poll and kqueue; NS5-2 exclusive both ways; NS5-3 ioctl
list; NS5-4 (N5) destroy while a **blocking** reader (no `O_NONBLOCK`)
sleeps in `tunread`: the reader returns 0, the destroy completes, writes
`ENXIO`, `POLLHUP`, no use after free (`DEBUG_MEMGUARD`,
`vm.memguard.desc` on the tun softc's malloc type); NS5-5 `NOPATHOPEN`
refuses root's path open; NS5-6 works after the tap moves; NS5-7 bhyve
`tapfd:` parse with and without `-R` (unit test, no vmm), `tap0` still
selects the tap backend; **NS5-8 (H2)** destroy, `IFNIOC_DESTROY`, owning
close and vnet removal while a data descriptor is held **idle** all finish
without its close, and the holder then sees the hang-up. Reds NS5-4, NS5-5,
NS5-8 (the lifetime-busy shape: NS5-8 hangs); **NS5-9 (N5)** data calls and
a close racing the destroy (test-kernel park point in `tun_destroy` after the
hang-up, before `tunfree`) touch no freed softc under memguard: calls return
the hang-up answers, the close does nothing; red with the softc pointer read
outside the net epoch."

### T0 (probe, no change)

"In one TCG guest with `-cpu EPYC,+svm,+npt,+nrip-save` (and QEMU's default
SVM set): record QEMU's warnings (in particular whether `nrip-save` is
dropped), `vmm` attach, and a `bhyveload`/`bhyve` boot of the smallest 5BSD
kernel; boot time. No source change."

### SB1 (SwitchBoard: `interfaces`, launch-main identity)

"After the FSB slice that lands G-1 (fields with `launch_jid`,
`svc_launch_token_image()`) and F-1.2 (`channel_message_audit_token`) is on
dev (rev 1.2 N9): (a) the `interfaces` manifest key (name,
rights from the 7.4 allowlist, `vlan_range`), parsed by the capbundle
library and SwitchBoard's bundle validation; SwitchBoard mints with
`ifnet_open`, applies `IFNIOC_LIMIT_VLAN`, delivers as `directories`;
switchboard.8 and the bundle schema manual. (b) At lookup (`naming.c`), for
a requester whose stamp maps to a unit, evaluate FSB G-1's
`svc_launch_token_image()` (uniqueid, `launch_jid`, execgen) on the lookup's
stamp, sharing G-1's `launch_execgen` latch (the first admitted message on
any path latches it; no second mechanism), and
report `SERVICE_IDENTITY_F_LAUNCH_MAIN` plus the stamped `uniqueid` and
`execgen` in `service_identity` (libservice). Pins: delivered rights and
range equal the manifest's; a right outside the allowlist rejects the
bundle; a missing interface starts the unit without it; the launched main
process gets the flag, its child (fork), a re-exec of it, and a copy of it in
another jail (`launch_jid`) do not; a lookup before and after the unit's
first unit-channel message latches the same execgen. Recheck
`build-bsd`'s capbundle validation."

### NB0 (tests only: BSDNetwork today)

"Pin at dev: admission caps (64 per label, global), `NOPRIVS` on workers, PF
session single `OpenStates`, binding by stamp. Kept by NB1."

### NB1 (BSDNetwork: gate, fabric, Stack, OpenStackPf)

"Kernel: `SYS_GATE_NETWORK` 0x2000, `SYS_GATE_ALL` 0x3ffb, the 7.4 list in
`sys_mac_priv_grant`; Capsule mints the gate from `capabilities`.
BSDNetwork: 7.2-7.9 (spawner and fabric worker before `NOPRIVS`, keeper,
pool with per-object ordering, six listeners, roles with the launch-main
flag and per-request stamp binding, journal keyed on label/uniqueid/
request_id, libmapstate state, Q, network and port build with learning off,
static MACs and commit-before-member, per-transaction pf, events,
reconcile), FIDL `added=2` and the evolution test, `libnetworkcmp` C API,
`config.c`, `bsdnetwork.ucl`, `BSDNetwork.8`, `libnetworkcmp.3`, book
`providers/network.md`. OC-2: take the drafted files from dev and re-apply
the draft at merge. Rev 1.4: NB1 starts after GP2 lands (7.3, 7.4; NB1's
privilege argument depends on it). **Rev 1.5/1.6: NB1 also starts after
GP4-OC part 1 (GP4-OC-1).** 7.4's grant exists only inside a `NETWORK`
token operation (mint, `td_gateop_cred` only) or a descriptor operation on
an `IFDF_GATEGRANT` descriptor whose minting token is live (use).
`sys_mac_priv_grant` gets no image-id branch for `SYS_GATE_NETWORK`. The
fabric worker's pool threads bracket each mint with `SYS_OP_ENTER`/
`SYS_OP_LEAVE` on the `NETWORK` token they inherited from the spawner
(7.3, rev 1.6). The `networkcmp.c` comment at the spawner fork says the
spawner and first fabric worker must be forked before `NOPRIVS`, and that
main closes its token copy right after forking the spawner. Pins (guests): NB1-1 (L4, M2) a `NOPRIVS` worker passed a
fabric vnet descriptor still fails `ifnet_create_at` (`EPERM`), while a
non-`NOPRIVS` test holder of a `NetworkStack` descriptor can create an
`epair` and not a `tap` (basic allowlist). Rev 1.4: NB1-1 stays `EPERM`
after CP1, because the mint checks run on the unmarked `cred_stack()` copy
(rule 1), which carries the caller's `CRED_FLAG_NOPRIVS` (GP2); CP1's C2
exemption does not apply to a mint. **NB1-1b (rev 1.4, GA2)**: BSDNetwork
main, after `service_provider_protect(NOPRIVS)`, pdforks a test child. The
switch is a GENERIC-TEST sysctl, `debug.bsdnetwork_test_fork`, read by
BSDNetwork at start only in a build with `BSDNETWORK_TESTING` (the test
stage's build; the release binary has no such path; review L6). That
child's `ifnet_create_child` on a delivered parent with `IFNR_SPAWN` is
`EPERM`, and the child's credential shows `CRED_FLAG_NOPRIVS` (kinfo
`KI_CRF_NOPRIVS`, GP2).

**What NB1-1b discriminates (rev 1.6, R2-M7):** it pins that main's fork
child holds no `NETWORK` token at all (rev 1.6: main closed its copy) and
therefore cannot mint. Its red is a branch where main keeps its token copy
open and the test child enters it: the child is then refused only by GP2's
flag, at condition (3). NB1-1b pins the token topology; GP2's flag is
pinned by GP2-1 and GP2-9, not here.

**NB1-21 (rev 1.5, H3):** a session worker (`capability` user, `NOPRIVS`)
sets the MTU through a fabric-minted tap descriptor with `IFNR_MTU` (0).
The same worker through a derived descriptor without `IFNR_MTU` is
`ENOTCAPABLE`, and its own `SIOCSIFMTU` by name is `ECAPMODE`.

**NB1-22 (rev 1.6, R2-M7):** the image-grant red. Under the same
`BSDNETWORK_TESTING` switch, the **spawner**, which has the BSDNetwork
image, is neither `NOPRIVS` nor in a token context, and holds the token,
calls `vnet_create` **without** `SYS_OP_ENTER`: `EPERM` on the branch. The
red is `sys_mac_priv_grant` with an image-id branch for `SYS_GATE_NETWORK`,
which returns 0 there.

**NB1-23 (rev 1.6, R2-M6):** after the unit is stopped and its token has
died, a test holder of a fabric-minted tap descriptor gets `EPERM` for
`SIOCSIFMTU` through it, while `IFNIOC_INFO` still answers. The red omits
the token-liveness check at use. **NB1-24 (rev 1.8, R3F-M2):** a non-`NOPRIVS`, tokenless test holder of a `NetworkStack` descriptor (`VNR_IFCREATE_BASIC`, minted by the fabric) calls `ifnet_create_at(epair)` with `IFNET_F_OWNING` and rights `INFO|FLAGS|MTU|DERIVE`: 0, and it sets the new `b`'s MTU through it. `ifnet_create_at(tap)` is `ENOTCAPABLE`. A `NOPRIVS` holder gets `EPERM` (NB1-1's first half). The red has no form (iii) (`EPERM`). **NB1-25 (rev 1.9, FC2-M2):** a `NetworkStack` holder whose vnet descriptor has `VNR_IFOPEN|VNR_IFCREATE_BASIC` calls `ifnet_open_at` on the stack's fabric-made `b` with `IFNR_DESTROY`: `EPERM`. The same open with `IFNR_INFO` gives 0. The red grants the union of the source's rights (the `IFNR_DESTROY` open gives 0). **NB1-1c (rev 1.7, R3-M2):** after start, main's descriptor table holds no `system` instance: a GENERIC-TEST kinfo read of main's files (`procstat -f`) shows no `system:network`, while the spawner's and the fabric worker's show one each. The red is libservice keeping its tracked dup (no `service_system_token_take`, or `inherit` gates activated). NB1-2 (L4) the fabric worker's
`jail_socket(S, AF_INET, SOCK_RAW)` is `EPERM` (raw privilege not granted);
NB1-3 roles: unlisted label refused; a listed unit's child process (fork of
the launched main) refused at admission; a request on a passed session end
from another process `EPERM`; compute calling an agent method `EPERM`; NB1-4
network build VLAN/FLAT/LOCAL from capability mode (rev 1.7, R3-M1: the first step is the fabric worker's `vnet_create` as the unprivileged `capability` user inside `SYS_OP_ENTER`, which gives 0; red: `PRIV_NET_VNET` checked on `td`, which gives `EPERM`), tag outside the range
`EPERM`, full unwind on injected failure at each step; NB1-5 bind before plug
and plug before bind; a tap never a member before its commit (test switch
park between commit and add); NB1-6 rules allow and deny real packets between
two fake VMs; MAC spoof and IP spoof dropped; MAC table not hijacked (static
entry stays); ARP spoof dropped (with OC-1 items 1, 2, 4 and NS4b; without
them `GetProtocolInfo` must not report `MAC_SPOOF`/`ARP_SPA`); NB1-7
`OpenPortData` with a stale `plug_gen` `ESTALE`, a wrong instance `ENOENT`,
`EBUSY` while held, again after close, `XFER_ONCE`; NB1-8 kill the fabric
worker during a bind: `ECONNRESET`, same-process retry replays, fake VMs keep
exchanging frames, `Reconciled`; a restarted client with the same
`request_id` gets a fresh answer (M6); NB1-9 kill the unit: exit does not
block on held data descriptors, everything destroyed, `FAILED`; NB1-10
`CreateStack` (N3): with `stack_bridge` configured, the epair's `a` is a member
of the stack bridge in the host, `b` works in the client's stack and passes a
packet to the host side, the returned owning `a` has only
`INFO|FLAGS|MTU|DERIVE` and its last close destroys the pair; without
`stack_bridge`, `epair` is `EOPNOTSUPP`; BSDNetwork's descriptor count back to
baseline, no `VNR_SYSCTL`; NB1-11 (H7) `OpenStackPf` with a
`VNR_PF`-only vnet descriptor returns a descriptor bound to that stack that
accepts exactly the scope's commands; a vnet descriptor with more rights
`EINVAL`; NB1-12 securelevel 2: fabric unavailable; NB1-13 (M7) a slow network
creation (test-kernel park in `vnet_create`) does not delay a port operation
on another network; NB1-14 (M1) each handed-out right set mints (no
`EPERM`); **NB1-15 (N4)** a session's `OpenStackPf` beyond
`pf_stack_per_session` is `EAGAIN`; a configuration whose reservation exceeds
the unit space is refused at load; a bind past the kernel cap fails a port
operation with a logged `EAGAIN`, not `ENXIO`; **NB1-16 (N7)** on a FLAT
network, an 802.1Q-tagged frame from a fake VM does not leave the uplink (a
listener on the provider side sees nothing), while its untagged frames do;
**NB1-17 (N1)** plug, bind, unbind, bind again cycles the tap Q→S→Q→S with no
`EPERM`/`EXDEV`; **NB1-18 (P3)** a `stack` label at `stack_max` gets `EAGAIN`
from `CreateStack` until one of its stacks is closed (the kept `VNR_INFO`
descriptor's hang-up lowers the count); `OpenStackPf` for a stack the label
does not hold live is `EPERM`, also across a new session; a configuration
violating the 5.3 inequality is refused at load; **NB1-19 (P3)** the existing
`OpenStates` path: a client vnet jail already holding
`net.pf.bound_units_max` bound descriptors gets `EAGAIN` (behaviour change
from dev, recorded in BSDNetwork.8 and UPDATING); **NB1-20 (P4)** two
`CreateStack` stacks attached to `stack_bridge` cannot exchange frames
through it (private ports), each still reaches a non-private uplink member.
Pairs against dev on `usr.sbin/BSDNetwork`,
`lib/libnetworkcmp`."

### CP1 (capprotect: descriptor-minted credentials; after Q14, NS1 and GP2; rev 1.4 narrowed, rev 1.5 per descriptor; GP1 folded in)

"Add `capprotect_noprivs(td)` (the query 2.2 rule 2 uses at mint). With
GP2 it is: the process is shielded `NOPRIVS` (condition 1), or
`td->td_realucred` carries `CRED_FLAG_NOPRIVS` (condition 2). With GP2,
`mac_capability_capprotect.c`'s `NOPRIVS` check (`:1007-1035`) refuses on
(1), (2), or (3): the checked credential carries `CRED_FLAG_NOPRIVS`.

**Rev 1.5 (review H1):** for a privilege checked on a credential carrying
`CRED_FLAG_DESCMINT` (2.2), CP1 relaxes conditions (1) and (2) only, and
**never (3)**. A marked credential never carries the flag (rule 2), so (3)
is false for it anyway. A fork child of a `NOPRIVS` holder is now refused
by (2) when it checks the parent's descriptors outside a qualifying
operation (CP1-G6). All three conditions below must hold (owner answer
Q-C, 2026-12-22; audit G-2; rev 1.5 review M1):

- **C1, the descriptor's own minted set** (rev 1.5, review M1). `priv` is in
  `td->td_descop_privs`: the union of the privileges that the descriptor's
  current rights were minted under. Compute it at the `TDP2_DESCOP` entry
  from `ifd_rights` through `ifdesc_privs[]` (and the design rights of 3.6
  and 4, `IFNR_JOIN`/`IFNR_MEMBERS`/`IFNR_SPAWN`, by the same table), or
  from `vd_rights` through the `VNR_*` table. Store it as a 64-bit bitmap
  indexed by a dense privilege index that `mac_capability_capprotect.c`
  defines over the static bound below. A narrowed or derived descriptor
  therefore exempts only what its own rights were minted for, even though it
  shares `f_cred` with its source (`ifnet_derive` `crhold`s it). Mints are
  not descriptor operations: `PRIV_NET_IFCREATE` and `PRIV_NET_VNET` are
  checked at mint, with the bit clear, and are **not** in the in-operation
  set. The static bound is the fixed table below; `td_descop_privs` is
  always a subset of it, and a `KASSERT` checks that.

  The rev 1.4 static bound, `cp_descmint_privs[]`, is a fixed table in
  `mac_capability_capprotect.c`, `cp_descmint_privs[]`, of network-object
  privileges: the privileges of `ifdesc_privs[]` (`if_desc.c:162-181`:
  `PRIV_NET_SETIFFLAGS`, `PRIV_NET_SETIFMTU`, `PRIV_NET_ADDIFADDR`,
  `PRIV_NET_DELIFADDR`, `PRIV_NETINET_ND6`, `PRIV_NETINET_SCOPE6`,
  `PRIV_NET_SETIFDESCR`, `PRIV_NET_SETIFMETRIC`, `PRIV_NET_SETIFCAP`,
  `PRIV_NET_ADDMULTI`, `PRIV_NET_DELMULTI`, `PRIV_NET_ADDIFGROUP`,
  `PRIV_NET_DELIFGROUP`, `PRIV_NET_HWIOCTL`, `PRIV_NET_SETIFPHYS`,
  `PRIV_NET_SETLLADDR`, `PRIV_NET_SETIFNAME`, `PRIV_NET_SETIFMAC`,
  `PRIV_NET_SETIFVNET`, `PRIV_NET_IFDESTROY`), plus `PRIV_NET_BRIDGE` and
  `PRIV_NET_LAGG`. Rev 1.5 drops `PRIV_NET_IFCREATE` and `PRIV_NET_VNET`
  from it (mint-only). Every entry must be in `prison_priv_check_impl`'s
  `PR_VNET` list. A GENERIC-TEST sysctl,
  `debug.capprotect.descmint_bound_check`, read from inside a vnet jail,
  runs `prison_priv_check` on each entry for the reader's credential and
  returns the first failing privilege, or 0 (rev 1.5, review L5). Never
  `PRIV_DRIVER`, `PRIV_FIRMWARE_LOAD`, `PRIV_KLD_*` or anything outside the
  `PR_VNET` list.
- **C2, thread scope.** The current thread is inside a descriptor operation
  for that very credential. `ifdesc_ioctl` (both swap regions,
  `if_desc.c:867-870` and `:901-954`) and the vnet descriptor ioctls set a
  new `td_pflags2` bit `TDP2_DESCOP`. They record the operation's
  credential and privilege set in new `struct thread` fields
  `td_descop_cred` and `td_descop_privs`, placed in the `td_startzero` region so fork and thread creation start with them clear (rev 1.6, R2-H2). The exemption requires
  `TDP2_DESCOP && cred == td->td_descop_cred`. A marked credential captured
  elsewhere (a tunnel's outer socket created with `curthread->td_ucred`
  during `SIOCSIFFLAGS`, audit G-14) is not exempt outside the operation that
  made it. **Nesting (rev 1.5, review L4):** entry uses
  `curthread_pflags2_set(TDP2_DESCOP)` (`proc.h:1529-1538`), which returns
  the saved state, and saves the previous `td_descop_cred`/`td_descop_privs`
  in locals. Exit restores all three with `curthread_pflags2_restore` on
  every path. Descriptor ioctls do not nest today; a `KASSERT` that the bit
  was clear on entry documents that, and the save and restore keep NODEBUG
  kernels correct if nesting ever appears. `TDP2_DESCOP` and `TDP2_GATEOP`
  (GP4-OC) are distinct bits; a gate operation inside a descriptor
  operation keeps both scopes.
- **C3.** The credential is not one of an `IFNR_DRIVER` mint (2.2 rule 6,
  NS1). At the `TDP2_DESCOP` entry, `KASSERT(!(cred is marked &&
  ifd->ifd_flags & IFDF_DRIVERMINT))`.

Such a credential's privileges were checked at mint, with `NOPRIVS` in
force for the minter, and it was never marked if the minter had `NOPRIVS`
(rev 1.3, P2; with GP2 this includes the minter's fork ancestry).

GP1 test hook (GENERIC-TEST, `options IFDESC_TEST_HOOKS`, row in
`sys/conf/test-options`): a cloner `ifdtest`. Its `if_ioctl` answers
`SIOCSIFMEDIA` (route `IFDR_HW`, right `IFNR_HW`, **not** `IFNR_DRIVER`, so
C1 is tested apart from rule 6) whose `ifr_media` names one of
`PRIV_DRIVER`, `PRIV_FIRMWARE_LOAD`, `PRIV_NET_SETIFMTU` or
`PRIV_NET_HWIOCTL` (written
`IFDTEST_PRIV(p)` below). It calls `priv_check(curthread, p)` and returns
that errno. The same handler on `SIOCSDRVSPEC` (route `IFDR_DRIVER`) serves
CP1-G2. On `IFF_UP` it creates a UDP socket with `curthread->td_ucred` and
keeps it. A read-only test sysctl, `debug.ifdtest.captured_check`, runs
`priv_check_cred(<captured so_cred>, PRIV_NET_SETIFMTU)` in the **reading**
thread, with `TDP2_DESCOP` clear, and returns the errno. Reads need no
privilege, so a `NOPRIVS` process can call it. No other credential is exempt: a process's own
older credentials (`so_cred`, `inp_cred`, `f_cred` of sockets and files it
created before `setuid`, `setgroups` or any `crcopysafe`) and every
`jail_socket` socket credential are unmarked and stay refused (N8, P2). Pins:
a `NOPRIVS` process uses an interface descriptor minted by another process
(`SIOCSIFMTU` succeeds), and one it minted itself before applying `NOPRIVS`;
a `NOPRIVS` root process cannot mint `IFNR_MTU` (`EPERM`) and its successful
privilege-free mints stay unmarked; it cannot bind a reserved port through a
`jail_socket` socket or a socket it created before `NOPRIVS` (`EACCES`: `in_pcb.c:969-972` maps a refused reserved port to `EACCES`; rev 1.5 correction);
`KASSERT`s in `proc_set_cred`/`cred_update_thread` hold (a test kernel run
with every mint path exercised).

Rev 1.4 pins, revised in rev 1.5 (GP1, guests, GENERIC-TEST, root):
- CP1-G1 (rev 1.5, review M1): a `NOPRIVS` holder of a root-minted `ifdtest`
  descriptor with rights `IFNR_HW|IFNR_FLAGS|IFNR_MTU` (marked) gets:
  - `EPERM` for `IFDTEST_PRIV(PRIV_DRIVER)` and
    `IFDTEST_PRIV(PRIV_FIRMWARE_LOAD)`;
  - 0 for `IFDTEST_PRIV(PRIV_NET_SETIFMTU)`.

  A descriptor derived from it with `IFNR_HW|IFNR_FLAGS` (no `IFNR_MTU`)
  gets `EPERM` for `IFDTEST_PRIV(PRIV_NET_SETIFMTU)`, though it shares the
  source's `f_cred`, and 0 for `IFDTEST_PRIV(PRIV_NET_HWIOCTL)`.
- CP1-G2: a root mint with `IFNR_DRIVER` is unmarked (the descriptor's
  `IFNIOC_INFO` flag `IFNI_F_MARKED`, GENERIC-TEST only). A `NOPRIVS`
  holder's `SIOCSDRVSPEC` with `IFDTEST_PRIV(PRIV_NET_HWIOCTL)` through it
  is `EPERM` (rev 1.5, review L3: an allowlisted privilege, so only the
  missing mark refuses it).
- CP1-G3: after the `NOPRIVS` holder brings the interface up through the
  descriptor (`IFNR_FLAGS`), its read of `debug.ifdtest.captured_check` is
  `EPERM`.
- CP1-G4: a descriptor minted by a fork child of a `NOPRIVS` process is
  unmarked, because the child carries `CRED_FLAG_NOPRIVS` (needs GP2).
- CP1-G5: inside a vnet jail, `debug.capprotect.descmint_bound_check`
  reads 0.
- CP1-G6 (rev 1.5, review H1): a `NOPRIVS` holder of a marked `ifdtest`
  descriptor (`IFNR_HW`) forks. Its child, whose credential carries the
  flag and which has no shield entry, gets `EPERM` for
  `IFDTEST_PRIV(PRIV_DRIVER)` and for `IFDTEST_PRIV(PRIV_NET_HWIOCTL)` on a
  root-minted **unmarked** `IFNR_DRIVER` descriptor it inherited. On the
  marked descriptor it gets the same answers as its parent (C1-C3 hold).

Every result is read synchronously from the ioctl or sysctl return; there
are no sleeps.

Reds (each fails at its own pin):
- the `cred != p_ucred` test (the reserved-port bind succeeds);
- the bit set before the mint checks (the `NOPRIVS` mint of `IFNR_MTU`
  succeeds);
- C1 removed (CP1-G1: `PRIV_DRIVER` returns 0);
- C1 as the rev 1.4 fixed list instead of `td_descop_privs` (CP1-G1: the
  derived descriptor's `PRIV_NET_SETIFMTU` returns 0);
- C2 removed (CP1-G3 returns 0);
- rule 6 dropped in NS1 (CP1-G2: the mint is marked and `SIOCSDRVSPEC` with
  `PRIV_NET_HWIOCTL` returns 0);
- `capprotect_noprivs()` without the GP2 flag test (CP1-G4: the child's
  mint is marked);
- capprotect without condition (2) (CP1-G6: the child's `PRIV_DRIVER` on
  the unmarked descriptor returns 0)."

### NB2 + BV1 (migration; guest announce)

"NB2: `PlugPort(DEST)`, STANDBY/ACTIVE, generation fencing, source unplug with
a held data descriptor. BV1 (`pci_virtio_net.c`): offer
`VIRTIO_NET_F_GUEST_ANNOUNCE`; after an inbound migration releases the
vCPUs, set `VIRTIO_NET_S_ANNOUNCE` and raise a configuration interrupt when
negotiated, acknowledge through the control queue
(`VIRTIO_NET_CTRL_ANNOUNCE_ACK`); otherwise send RARP frames with the device
MAC on the backend, count and intervals bhyve configuration with documented
defaults (QEMU's model). bhyve.8. Pins: the two-guest choreography with fake
VMs (dest ready before switch-over; frames reach the destination; an
upstream bridge relearns; source unplug last; rollback leaves the source
untouched); BV1 both paths on a test backend; the port policy passes the
guest's GARP/NA and the RARP frames, and drops a RARP with another MAC."

### NS6 (kernel: model A; after NB2)

"Implement section 9: `cr_netprison`, `cred_netprison`, `CRED_TO_VNET`,
`do_jail_attach` clearing, `vnet_enter` 1047 (`AUE` 43999) with every check
under `allprison_lock` and the no-new-privileges rule; `prison_net_flag`;
every row of 9.4 (one commit per group, the site list in the message; rerun
the grep first and add new hits); kldload and NFS refusals; `vnet_enter.2`
(Changes/Keeps table, the root and set-id statements). Pins: NS6-1 entering:
new sockets, `getifaddrs`, routes, `net.fibs` are the stack's; old sockets
keep theirs; children and exec inherit; no leave; NS6-2 the Keeps column one
check each; NS6-3 a non-vnet jail's root enters a child stack, configures its
epair half, the jail address restriction and `allow.raw_sockets` do not bind
there, source selection and pcb lookups use the stack (`prison_flag` sites);
NS6-4 `jail_attach` after entering clears it; NS6-5 `p_fibnum` out of range;
NS6-6 dq attached caller refused; **NS6-7 (H6)** a nobody process enters and
execs a set-uid-root test binary: it runs with the caller's uid; a root
enterer keeps set-id; the flag survives a later `jail_attach`; NS6-8 kldload
and an NFS mount `EOPNOTSUPP` while entered; NS6-9 `/dev/pf` open in the
entered stack; NS6-10 a capability-mode entered process writes a VNET sysctl
of its stack only through `kern_sysctl.c:2417`'s network-prison rule; NS6-14
icmp6 node info of a network-only stack answers with that prison's empty
hostname, not the entered process's jail's. Reds: no hold in `crcopy`
(memguard), `prison_flag` unchanged (NS6-3), no no-new-privileges (NS6-7)."

### OS1-OS3 (ports, OpenStack agent)

- **OS1**: `networking-5bsd` and `neutron-5bsd-agent` (8.1), unit manifest
  with the `agent` label (the agent is the unit's main process); **the rc.d
  script and unit run the agent in the foreground** (no daemonizing fork, no
  `daemon(8)` wrapper), or it gets no role (7.5, N9); tests with a fake
  fabric; functional against NB1.
- **OS2**: `bsd_tap`, `VIFBsdTap`, `vif_plug_bsd`, Nova conversion, XML with
  port and plug metadata, plug-event wait for bhyve, live-migration flags,
  `force_config_drive` handling per Q13; nova-compute's rc.d script and unit
  run it in the foreground (N9).
- **OS3**: libvirt bhyve: `OpenPortData(instance_uuid, port_id, plug_gen)`,
  `tapfd:<n>`, bhyve launched after `cap_process(SET_NONE)`, migration
  callbacks; libvirtd (and `virtbhyved`) run in the foreground under
  SwitchBoard (`--daemon` not used; N9).

## 14. Residuals

- **R1** Model A: host root inside a network-only stack is still host root;
  no root containment. Privilege cannot be gained through an entered stack
  (9.2).
- **R2** Descriptors and sockets keep a removed stack dying with its loaned
  interfaces until they close (owner's Q7/Q8 class).
- **R3** BSDNetwork compromise (exact, 7.4, rev 1.2 N2): host L2 topology
  among the listed interfaces; vlans with tags inside the delivered range and
  epairs on listed bridges (flags, MTU, moves into its stacks, destroy); tenant
  traffic in its stacks. No host-stack address, link-layer address, name,
  label, route or pf change.
- **R4** A BSDNetwork unit crash destroys every tenant network (7.9) until
  Q3.
- **R5** IPv6 ND target spoofing not filtered; IPv6 source anti-spoof covers
  data traffic.
- **R6** DHCP, metadata, routers, floating IPs not designed (Q13).
- **R7** QoS through dummynet not in v1.
- **R8** bpf by interface descriptor not designed.
- **R9** dq reports network-only prisons as child jails (no flag).
- **R10** No OES event for `vnet_enter`.
- **R11** Physnets that appear after BSDNetwork started need a unit restart.
- **R12** Neutron's stock RPC fences completions by device and host only.
- **R13** A vnet per tenant network (`VNET_SIZE`, constructors; slow under
  WITNESS); measure on the quiet bhyve host.
- **R14** Until OC-1 items 1, 2 and 4 land, the fabric offers no MAC or ARP
  anti-spoofing and the ML2 driver refuses ports with port security (H1).
- **R15** `CreateStack` clients share `stack_bridge` at L2 (rev 1.3, P4):
  their `a` halves are private ports, so they cannot reach each other through
  it, but each can send any frame (ARP, spoofed MACs) toward the bridge's
  non-private members and its uplink; the bridge carries no host address, and
  what lies upstream of it is the administrator's policy.

## 15. Owner questions (each with a recommendation)

- **Q1 Stacks and model A.** Network-only prisons and vnet descriptors now
  (NS1, whole-credential re-home); model A (`cr_netprison`, `vnet_enter`, no
  leave, no-new-privileges after an unprivileged enter) as NS6 after the
  OpenStack path? *Recommended: yes.*
- **Q2 Object rights.** `VNR_*` behind `CAP_IOCTL`, one Capsicum bit
  (`CAP_JAIL_VNET`)? *Recommended: yes.*
- **Q3 Descriptor store.** Should SwitchBoard keep descriptors a unit asks it
  to keep, until the unit stops or the boot ends, so a BSDNetwork crash does
  not destroy tenant networks? It dies with SwitchBoard (which reboots), so it
  adds no SwitchBoard survival. *Recommended: yes, a slice after NB1; until
  then R4, with main as keeper covering fabric worker crashes. Alternative: a
  separate minimal keeper process inside BSDNetwork.*
- **Q4 Isolation.** Stacks only in v1, `RDOMAIN` refused? *Recommended: yes.*
- **Q5 BSDNetwork privilege.** `SYS_GATE_NETWORK` through `sys_mac_priv_grant`
  with the list derived from handed-out rights (7.4), used by the pre-`NOPRIVS`
  fabric worker and its descriptors? *Recommended: yes.*
- **Q6 Fabric caller identity (rewritten, H9).** Grant a role only to a
  configured unit's **launched main process**, decided by SwitchBoard with
  FSB's launch-token binding (pdfork-recorded uniqueid, latched execgen) and
  reported in `service_identity`; children of the unit (bhyve, image tools)
  get no role; `OpenPortData` bound to `(instance_uuid, plug_gen)`; bhyve
  launched with no fabric route. *Recommended: yes; it reuses FSB's mechanism
  (G-1's `svc_launch_token_image()` with `launch_jid`, F-1.2's accessor,
  G-1's shared `launch_execgen` latch), so SB1 waits for the FSB slice that
  lands G-1, and the three OpenStack daemons run in the foreground (rev 1.2,
  N9).*
- **Q7 Who may declare `system.network.fabric`.** *Recommended: only bundles
  the administrator installed under `/Capabilities/Apps` whose label is in
  `fabric.roles`; no wildcard.*
- **Q8 Descriptor-only VM taps.** *Recommended: yes.*
- **Q9 Port security (reframed, H1).** Port security needs, together: member
  input filtering before learning (OC-1 item 1), `pfil_onlyip=1`, tap members
  without learning plus static MAC entries (`IFNIOC_BRIDGE_SADDR`), and
  `arp-spa` in 5BSD's `pf_ether.c`, plus (rev 1.2, N7) bridge VLAN filtering
  with every tenant-bridge member untagged-only, so a VM cannot reach another
  VLAN through a FLAT uplink. Adopt all five? *Recommended: yes; until the
  first four land, ports with port security stay unbound (R14); VLAN
  filtering is unconditional for every tenant network.*
- **Q10 OC-1 and OC-2 (widened).** OC-1 is coordination with your
  `if_bridge.c` draft: member-input link-layer pfil before learning with ARP
  and REVARP, `pfil_onlyip` semantics, the add/delete and static-entry body
  splits, `sc_dying` (span add included), the hook, and the
  `IFBRF_VLANFILTER` body by pointer (items 1-7). OC-2: the `networkcmp.c` and
  `bsdnetwork_probes.h` changes. Who lands what, in which order?
  *Recommended: your drafts first, then OC-1's items and NB1 on top, in
  review.*
- **Q11 Test hardware.** *Recommended: T0 first; then one physical VT-x/AMD-V
  host for the single-host gate (two bhyve instances, two tenant stacks, a
  local live migration); then two hosts and a switch for C1.*
- **Q12 Securelevel.** Keep pf's rule for delegated stacks (fabric
  unavailable at securelevel ≥ 2)? *Recommended: yes.*
- **Q13 DHCP and metadata in v1 (M10).** "Finish OpenStack" reads as a
  working tenant network, but no DHCP, metadata or L3 agent is designed.
  *Recommended: v1 requires `force_config_drive` with static network data
  (documented, and the ML2 driver reports no DHCP); a follow-up design runs
  dnsmasq and the metadata proxy in a network-only stack per network, a
  natural NS6 consumer.*
- **Q14 `NOPRIVS` and descriptor credentials (M2; rewritten in rev 1.2, N8).**
  capprotect's `NOPRIVS` is keyed to the calling process, so a `NOPRIVS`
  process cannot use any interface or vnet descriptor (handlers run
  `priv_check` on the descriptor's credential under the caller's pid). Should
  `NOPRIVS` exempt **only credentials marked `CRED_FLAG_DESCMINT`**, the ones
  minted as a descriptor's authority (2.2), and nothing else? A
  `cred != p_ucred` test would also exempt a process's own older credentials
  (sockets and files it made before `setuid`, `setgroups` or `vnet_enter`),
  letting a process that held root regain privilege through them after
  `NOPRIVS`. The mark is set only after the mint's privilege checks passed
  with `NOPRIVS` in force, never for a `NOPRIVS` minter, and never on
  `jail_socket` socket credentials, so a `NOPRIVS` process cannot mark its
  own mints (rev 1.3, P2). *Recommended: yes, marked credentials only, under
  those three rules. Slice CP1 after the answer; NB1 does not depend on it
  (its pins state today's behaviour).*
  **Owner answer 2026-12-22: yes** (marked credentials only, under the three
  rules; CP1 approved for implementation).
  **Rev 1.4 narrowing (owner answer to the global-privileges audit Q-C,
  2026-12-22: yes).** The exemption applies only:
  - (C1) to a fixed allowlist of network-object privileges, all in the
    `PR_VNET` list, never `PRIV_DRIVER`, `PRIV_FIRMWARE_LOAD` or `PRIV_KLD_*`;
  - (C2) while the current thread is inside a descriptor operation of that
    credential (`TDP2_DESCOP`, `td_descop_cred`);
  - (C3) to credentials not minted with `IFNR_DRIVER` (2.2 rule 6, NS1).

  Reason: `ifdesc_ioctl` runs every handler under `f_cred`, so without C1-C3
  a marked credential would carry any privilege a driver checks (for example
  ixl's `PRIV_DRIVER` before NVM access) past `NOPRIVS`. With Q-A (GP2)
  `NOPRIVS` is also inherited by fork, so "never for a `NOPRIVS` minter"
  covers fork children. NB1 now depends on GP2 (7.3, 7.4). CP1 text: 13.
  **Rev 1.5 (design review 1, H1 and M1).** C1 is the descriptor's own
  minted set (`td_descop_privs`, computed from its rights), not a fixed
  list. The exemption relaxes only the shield and the thread's real
  credential (`td_realucred`); it never relaxes a flagged checked credential.
  Rev 1.6: gate tokens get no `NOPRIVS` exemption (the simplification for round 2
  R2-H4; owner question Q-M, unanswered, recommendation revised).

- **Q15 Owning holds on a network-only prison, and the NS1 approval (code
  review 2, `reviews/openstack-ns0-ns1-review-2.md`).**
  **Owner answer 2026-12-23: yes to all three.**
  1. `jail_get(JAIL_OWN_DESC)`, `jail_set(JAIL_OWN_DESC)` and coalition
     enlistment refuse a network-only prison with `EPERM`: closing such a
     descriptor, or terminating the coalition, would remove the stack under
     its users. Only the owning descriptor of `vnet_create(2)` removes it. On
     kern/netstack-ns1: 2cd024ee820 (`kern_jail_get`) and 79994bd1edc
     (`coalition_enlist`); `jail_set` already refused every update.
     `JAIL_GET_DESC` still gives a descriptor that does not own the prison.
     `jail_remove(2)` and `jail_remove_jd(2)` refuse it with `EPERM` too, as
     before. Pins: `ns1_owner_test`.
  2. The design approval covers `vnet_create(2)` and `vnet_open(2)`.
  3. The NS0/NS1 merges may replace the matching parts of the /usr/src
     drafts after a patch is saved under /usr/obj; NS2 and unrelated hunks
     stay.

## 16. Conflicts with earlier owner decisions

None reversed.

| Decision | Here | Status |
|---|---|---|
| vnet design Q2 (re-home the whole credential) | Applied to every stack object, network-only stacks included (M9) | kept (rev 1.0's network-prison-only re-home withdrawn) |
| Interface design DDR item 6 | Cross-stack mints re-home the source credential (item 8) | extension |
| Interface design H1 | Kept | kept |
| "SwitchBoard crash is fatal" | Q3's store is unit survival and dies with SwitchBoard | no conflict (reviewer agrees) |
| C1 "migration must work" | Designed end to end; verified on bhyve only on hardware unless T0 succeeds | flagged (Q11) |
| FSB B1 option (a) (launch token as identity) | Reused for fabric roles (Q6) | followed |
| Coordinator: broker is BSDNetwork | Followed | followed |
| No polling, no hard-coded constants | Events, kqueue; limits and thread count from configuration or the CPU count; BV1 counts are configuration | followed |
| Tests in VMs only | All evidence in guests; Q11 asks for separate hardware, not the host | followed |
| Q14 answer 2026-12-22 (marked credentials exempt from `NOPRIVS`) | Narrowed by the same day's audit answer Q-C: allowlist, thread scope, no `IFNR_DRIVER` | narrowed by the owner (rev 1.4) |
| Rev 1.3 7.3 ("`NOPRIVS` inherited by pdfork") | Was false on dev; Q-A makes it true through GP2's credential flag | corrected (rev 1.4) |
| Q5 answer 2026-12-21 (`SYS_GATE_NETWORK` through `sys_mac_priv_grant`, "used by the pre-`NOPRIVS` fabric worker and its descriptors") | Kept, but rev 1.5 (review H3) removes the image-id key. The grant applies inside a `NETWORK` token operation (mint) or a descriptor operation on an `IFDF_GATEGRANT` descriptor (use), per GP4-OC-1. Rev 1.6: the mint grant covers only the mint credential; the use grant requires the minting token live; the token reaches the fabric worker by inheritance from the spawner, and main closes its copy (7.3). NB1 therefore follows GP4-OC-1 (13) | refined (rev 1.5, 1.6); the owner's audit answers Q-D to Q-F and the object-capability direction of 2026-12-22 drive it |

## 17. Cost

- `CRED_TO_VNET` gains one pointer test after NS6 only.
- Membership: the detach sx shared, a flag test; nothing on packet paths.
- Member-input link-layer pfil (OC-1) runs only where
  `pfil_member_l2=1` and a link-layer hook is attached.
- pf: a scope lookup per scoped ioctl.
- Data descriptors: the driver's own calls plus a per-call busy pair.
- BSDNetwork: two more processes (spawner, fabric worker) and a pool.
- A vnet per tenant network (R13).

### Rev 1.3a: review round 4 lows folded into the NB1 handoff (coordinator, 2026-12-20)
- R4-Q1: the kept per-stack `VNR_INFO` descriptor can be the stack's last prison reference, so its close runs `vnet_destroy`. It is held by the fabric worker (not BSDNetwork main) and closed on a pool thread, preserving M7. The `nofile` formula adds `Σ stack_max`.
- R4-Q2: `OpenStates` pf units, now charged to each client's jail, are bounded by an `OpenStates` issuance limit per label that enters the config-load inequality alongside `Σ(stack_max × net.pf.bound_units_max)`; `fabric.pf_host_reserve` is not relied on for it.
Review: reviews/network-stacks-and-broker-review-1.md, round 4 READY.

### Owner status (updated 2026-12-21)
The owner directed implementation of the port and accepted the recommended
answers for Q1-Q9 and Q12 (2026-12-21). Q14 was approved on 2026-12-22,
not 12-21 (rev 1.5 correction, review L11; the 12-21 mention is not the
binding approval). Q10's order remains: owner
if_bridge/BSDNetwork drafts first, then OC-1 and NB1 on top, in review. The
owner drafts are present as uncommitted changes in `/usr/src`; preserve them
and verify any re-applied version against their diff. Q11: T0 failed, so VM
boot/migration qualification needs physical VT-x/AMD-V hosts; AMD nested SVM
on this host remains experimental and is not substituted for that gate. Q13:
v1 requires `force_config_drive` with static network data; DHCP/metadata are
follow-up work.

### T0 result (2026-12-20, OpenStack run OS-C1)
In a QEMU/TCG guest on this host, the CPU shows AMD SVM with nested paging (NP, NAsids=16) but "SVM: NRIP Save feature not available", and vmm.ko fails to load (MOD_LOAD error 6). bhyve cannot run in our guests: VM boot and live migration need physical VT-x/AMD-V hosts (owner Q11 answer: physical hosts).


### Implementation detail, 2026-12-22: bounded Fabric Snapshot

Snapshot remains a required NB1 operation. Its bounded-page contract is
recorded in `openstack-fabric-snapshot-contract.md`: one immutable capture
per admitted agent session, UUID-ordered networks then ports, at most 16
records per page, and the same nonzero Watch watermark across all pages.
This accommodates CHAN_MAX_MSG=14336 and configured fabrics larger than a
single reply. Schema addition alone is not live-provider or client evidence;
all listed integration and qualification requirements remain open.

### Implementation detail, 2026-12-22: OpenStates reservation configuration

The isolated provider's R4-Q2 arithmetic uses explicit
`clients.<label>.pf_states_max` nonnegative uint32 allowances. Their sum is
added to the Fabric threads and stack reservation; the field is not inherited
from `default`. Absence contributes zero to the calculation. This implements
configuration and arithmetic only: the runtime currently refuses any explicit
setting, including zero, because issuance/lifetime accounting is unfinished.
Existing configurations without the field retain current behavior. Worker
exit must not be used as evidence that a delivered PF descriptor was closed.
The remaining enforcement/restart requirements are tracked in
`2026-12-22-openstack-pf-budget-omits-openstates.md` under 5bsd-issues.

### Implementation detail, 2026-12-22: journal count default and retention draft

The configuration now resolves absent `journal_per_client` to `max_ports`;
explicit positive overrides are independent of key order. This implements the
count default only, with Fabric runtime still disabled. Proposed finite scalar
retention, persistent retired-ID fencing, in-flight backpressure and remaining
descriptor-reply/client-retirement decisions are recorded in
`openstack-fabric-journal-contract.md`. That draft is not a completed or
reviewed provider journal; no unlimited replay guarantee is established.
