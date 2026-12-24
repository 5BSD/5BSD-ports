# Envoy ports completion audit — 2026-12-22

> Superseded in part (2026-12-23): written before the commits and before code
> review 1. Current state: `envoy-ports-implementer-checklist.md`, section
> "Fix round 1", and the first section of the Desktop handoff. The "Offline
> build" row is wrong: `post-fetch` is removed and the closure is in distinfo.

Status: incomplete. This is a requirement/evidence map, not a READY decision.
Source requirements: Desktop/5BSD-Envoy-port-status-2026-12-20.md, original
handoff sections Owner direction, Envoy proxy, Gateway/Agent Router and their
planned guest tests; process.md and implementer-checklist.md. Later owner
instructions waive the heavy-build lock and guest slot, not qualification.

Paths below abbreviate /usr/obj/5BSD-envoy-work as EW and
/usr/obj/5BSD-envoygw-work as GW. All paths and source claims in this audit
were inspected; inherited overall VM verdicts still need final evidence review.

| Requirement | Inspected evidence | State / remaining proof |
|---|---|---|
| Isolated worktrees; preserve owner main checkout | git status of 5BSD-ports-envoy and 5BSD-ports-envoygw shows the pending port/account changes | Implemented; commits, merge and push outstanding; never use owner checkout |
| Envoy 1.40.2, Bazel 9, isolated caches | www/envoy/Makefile pins version, bazel9>=9.3.1, private WRKDIR roots, --nohome_rc/--nosystem_rc | Recipe present; r2 failed OpenJDK SIGILL; r3 using interpreted Java is running |
| Offline build after dependency fetch | post-fetch fills DISTDIR/bazel-repository-cache; do-build uses --repository_disable_download and locked modules | Recipe present; fresh-cache clean build must demonstrate completeness; flag alone is not proof of network isolation |
| Declared build dependencies in clean environment | Makefile declares Bazel, yq, Python, Linux userspace; amd64-only generator documented | Clean-builder r3 session1344 reached Bazel repository mapping/fetch; r2 JVM crash and r1 startup failure recorded |
| FreeBSD executable, bundled private BoringSSL | Existing archive identity/ELF checks recorded in handoff; README describes bundled library and no base OpenSSL | Recheck final clean-built archive and tie checksum to reviewed recipe |
| Envoy account, rc, sample, package message/docs | Makefile USERS/GROUPS envoy; UID414; files/envoy.in, envoy.yaml.sample, pkg-message.in, README | Current basic guest serial records unprivileged rc/proxy/stop passes |
| HTTP proxy and graceful drain | EW/runs/envoy-basic-uid414-r2/serial.log ENVOY_PASS records proxy, drain, stop | Smoke pass; review/evidence gate outstanding |
| Hot restart works or documented unsupported | README and Makefile explicitly disable hot_restart | Unsupported path explicitly documented, as allowed by brief |
| SPIRE SDS mTLS, unauthorized identity rejection, rotation | EW/runs/envoy-spire-sds-r2/serial.log all four ENVOY_SPIRE_PASS entries and EXTRA_SCRIPT_STATUS=0 | Application smoke pass; provider exit0/VM_CLEAN and natural poweroff; cron watchdog failure remains, so no unqualified clean-shutdown claim |
| Gateway 1.10.1 and Agent Router 1.3.0 Go ports | Isolated port Makefiles, GO_MODULE, package/check-plist records | Packages built; final reviewed artifact set still needed |
| Compatible Envoy version | Agent source cmd/aigw/download_envoy.go pins 1.40.2; Gateway release deployment fixtures use v1.40.2; both port RUN_DEPENDS >=1.40.2 | No version conflict observed; final package metadata must retain expected dependency |
| Standalone services, dedicated users, samples, honest limitations | UID805 envoy_gateway, UID415 agent_router; USE_RC_SUBR, sample files, README in both ports | Source/artifacts present; Gateway runtime and prior Agent rc checks passed; new Agent archive qualification pending |
| Gateway standalone status rechecked for release | src/gw/gateway-1.10.1/site/content/en/v1.10/tasks/operations/standalone-deployment-mode.md says experimental, not production | README preserves this limitation |
| Gateway routes file resources and live route changes without restart | GW/runs/envoy-gateway-native-r1/serial.log has traffic/reconfiguration/stop and private-credential passes | Smoke pass; does not exercise enabled native RLS |
| Agent OpenAI request to local mock | GW/runs/agent-router-native-r1/serial.log AGENT_ROUTER_PASS | Prior archive smoke pass; corrected local-certgen package r4 session87986 in application phase; verdict pending |
| Agent actual token rate limit | r1 failed numeric Redis address validation; r2 timed out before routing; r3 failed token startup on prior archive, r4 running on pre-SDS-fix package; fixture asserts Redis totals8/16, tenant isolation,429,outage500 | Incomplete; cannot substitute request-count limits or basic routing |
| Agent standalone MCP if supported | r1 serial records local tool exposure/call pass | Standalone MCP supported by observed smoke; current archive final run pending |
| Optional backend SPIRE mTLS for Gateway/Agent | No dedicated Gateway/Agent backend test | Optional, not a completion gate; do not imply covered by separate Envoy SPIRE run |
| Host SDS and generated certificate identities agree | Both ports now select localhost in host SDS, preserving envoy-gateway for Kubernetes; all four regression binaries compiled; 6/6 affected patches reconstruct source | Both packages rebuilt and passed plist/metadata checks; new Gateway and Agent smoke inputs frozen, no runtime verdict |
| Native RLS added to meet token requirement | RLS pinned to Gateway server revision; package cd11f9c926a45869573e5aa1c8633382b6637c3af652cb4abdeacf0a8d61df2e passed package/plist/metadata | Gateway lifecycle six-case green and two negative controls passed smoke; current Agent vendor lifecycle reports pass; enabled runtime and independent review still needed |
| Test waits and checked cleanup | Future Agent uses kqueue events, Redis MONITOR and post-bind RLS log; cleanup failures now fail final marker | Future basic/Gateway/SPIRE/RLS fixtures now use events; basic metric smoke37044 passed VM_CLEAN; new helper/other fixtures need guest smoke and review. RLS bound matches pinned 300s upstream grace. |
| Independent source review followed by final evidence check | No completed review | Required; clear implementer checklist first; current new-harness runs are smoke evidence |
| Commit/merge/push to 5BSD-ports main | Both isolated trees still have uncommitted changes | Required after qualification; resolve combined UID/GID/root metadata changes in isolated integration checkout |
| Final Desktop handoff | Living status document updated | Final versions, checksums, reviewed commit IDs, actual limits and evidence still required |

Do not mark the goal complete while any required row above remains incomplete.
No base source/build frontend changes are implied by this ports audit.
