#!/bin/sh
# run-limits-e2e.sh -- the "limits pod" end-to-end proof of
# ~/5bsd-designs/kubernetes-e5-runtime-enforcement.md section 6.3, as written
# in ~/5bsd-designs/k8s-limits-pod-e2e-runbook.md (read that first).
#
# usage:
#   sh run-limits-e2e.sh dry-run     (default) check every prerequisite, print what is missing; starts nothing
#   sh run-limits-e2e.sh plan        print the stages `run` would execute, with the commands; starts nothing
#   sh run-limits-e2e.sh run         execute (refuses unless dry-run reports 0 missing)
#   sh run-limits-e2e.sh stage NAME  run one stage of `run` (cp, worker, join, registry, gate, pods, measure, mutation, cleanup)
#
# NOTHING here is run by the preparation task.  `dry-run` and `plan` are read-only
# (ps, sockstat, df, ls, git merge-base on /usr/src without touching its index).
# `run` launches QEMU guests: it must go through the guest-slot queue
# (/usr/obj/dq-guest-slots/fair-slot.sh) and must only be started when the host is quiet
# (see HOST_LOAD_MAX) and the owner/coordinator has said go.
#
# Every external path is an overridable variable.  Evidence goes under
# $E (a NEW directory per run; the script refuses to reuse one).
#
# Exit status: dry-run 0 = nothing missing, 1 = something missing; run: 0 = PASS verdict.

W=${W:-/usr/obj/5BSD-e2e-wrk}
RUN=${RUN:-e2e-$(date -u +%Y%m%dT%H%M%SZ)}
E=${E:-/usr/obj/5BSD-k8sbase-evidence/$RUN}

# ---- profile ------------------------------------------------------------------------------
# cpu:      E5-0..E5-2 only (CPU quota, nested pod quota, declared-all rule, negative
#           control).  Needs kernel bits 0x1|0x8, the _29/_69/_39 package set and an
#           E5-2 mutation binary; no memory gate, no memory pod, no E5-3/E4a marker.
# combined: adds the E5-3 memory pod (128 MiB cap, OOMKilled, own-domain mem_oomerr);
#           needs bit 0x4 (the owner-held flip), _31/_71/_40 (E5-3 review 1 fixes:
#           ocijail r31, CRI-O r71, kubelet r40) and the E53/E4A markers.
PROFILE=${PROFILE:-combined}
case "$PROFILE" in
cpu)      pkgset_default=package-set-result.before-e53.json; want_ocijail=_29; want_crio=_69; want_kubelet=_39; mut_default=ocijail-mut-e5-2; want_bits=9 ;;
combined) pkgset_default=package-set-result.json; want_ocijail=_31; want_crio=_71; want_kubelet=_40; mut_default=ocijail-mut-e5-3; want_bits=13 ;;
*) echo "PROFILE must be cpu or combined (got '$PROFILE')" >&2; exit 2 ;;
esac

# ---- inputs (the prerequisites; see the runbook, section 2) ---------------------------------
PORTS=${PORTS:-/usr/obj/5BSD-ports-e5lab}               # current local E5-3 candidate + merged E5-2 tooling
TOOLS=${TOOLS:-$PORTS/Tools/5bsd-cloud}                 # join-worker.py & friends (include e362d3b7e62)
E51_TIP=${E51_TIP:-cc7f1a14ecc}                         # k8s/e5-1 HEAD named by the task
E52_TIP=${E52_TIP:-4cf9804ff14}                         # rewritten k8s/e5-2 tip in e5lab
SRC=${SRC:-/usr/src}                                    # read-only: git merge-base only
KERNEL_E2N=${KERNEL_E2N:-ee0b74adae1}                   # dev merge of kern/rdom-e2n
BASE_SOURCE_HEAD_FILE=${BASE_SOURCE_HEAD_FILE:-$W/inputs/BASE_SOURCE_HEAD}   # one line: the /usr/src commit the base repo was built from
BASE_PROVENANCE=${BASE_PROVENANCE:-$W/inputs/system-packages-provenance.json}
PACKAGE_SET_RESULT=${PACKAGE_SET_RESULT:-$W/inputs/$pkgset_default}  # prepare-worker-package-set.py result.json (schema 2)
PKGDIR=${PKGDIR:-$W/packages}                            # the three E5 archives of the profile (cpu: _29/_69/_39, combined: _31/_71/_40)
E51_GREEN=${E51_GREEN:-$W/evidence/E51_GREEN}            # lane marker: E5-1 gates green
E52_GREEN=${E52_GREEN:-$W/evidence/E52_GREEN}            # lane marker: E5-2 gates green
E53_GREEN=${E53_GREEN:-$W/evidence/E53_GREEN}            # lane marker: E5-3 focused gates green, exact ports candidate recorded
E4A_GREEN=${E4A_GREEN:-$W/evidence/E4A_GREEN}            # E4a-1a/1b kernel guest, WITNESS and exact OOM counter gates
WORKER_DIR=${WORKER_DIR:-$W/worker}                      # guest.img, image-receipt.json, inputs.json (+ known_hosts) of the NEW image
CP_DIR=${CP_DIR:-$W/cp}                                 # run 24b CP with run 29 fixups
CP_SSH_PORT=${CP_SSH_PORT:-25471}
CP_LINK_PORT=${CP_LINK_PORT:-22464}
CP_CPUS=${CP_CPUS:-4}
WORKER_SSH_PORT=${WORKER_SSH_PORT:-22264}
WORKER_KEY=${WORKER_KEY:-/usr/obj/5BSD-k8sbase-worker-keys/worker_ssh}
WORKER_NAME=${WORKER_NAME:-5bsd-worker2}
WORKER_IP=${WORKER_IP:-172.30.55.22}
CP_IP=${CP_IP:-172.30.55.1}
PF_SAMPLE=${PF_SAMPLE:-/usr/obj/5BSD-k8sbase-run24-cni-gen/pf.conf}
CNI_SUPERNET=${CNI_SUPERNET:-10.244.0.0/16}
REGISTRY_SCRIPT=${REGISTRY_SCRIPT:-$TOOLS/probe-registry.py} # E5-lab catalog pins the memory-capable r3 burner
REGISTRY_HOLD_SCRIPT=${REGISTRY_HOLD_SCRIPT:-$W/registry/probe-registry-hold.py}
BURNER_IMAGE=${BURNER_IMAGE:-127.0.0.1:5000/5bsd/native-burner@sha256:fe8078fd4fa8a6466f8a54eb653553a2e8a082861254ea4539a54a24cee2c950}
PROBE_IMAGE=${PROBE_IMAGE:-127.0.0.1:5000/5bsd/native-probe@sha256:ea21dcf744d640ec861110001a00579822eb60b67d04d720bca59068abd99515}
OCIJAIL_MUT=${OCIJAIL_MUT:-$W/guest-extra-dir/$mut_default} # no-enforcement build of the profile's ocijail, negative CPU control
OCIJAIL_ROOT=${OCIJAIL_ROOT:-}                           # ocijail --root of CRI-O; found at run time if empty
CRICTL_ENDPOINT=${CRICTL_ENDPOINT:-unix:///var/run/crio/crio.sock}
NS=${NS:-cloud-test}
MANIFESTS=${MANIFESTS:-$W/manifests}
FAIR_SLOT=${FAIR_SLOT:-/usr/obj/dq-guest-slots/fair-slot.sh}
NSLOTS=${NSLOTS:-4}
MIN_FREE_GB=${MIN_FREE_GB:-60}
HOST_LOAD_MAX=${HOST_LOAD_MAX:-12}                      # 1-minute load average above which a run does not count
WINDOW=${WINDOW:-60}                                    # seconds per throttling measurement (design 6.3 step 2: 60 s)
QUOTA_MILLI=${QUOTA_MILLI:-500}

mode=${1:-dry-run}
missing=0
ok()   { printf 'OK       %-5s %s\n' "$1" "$2"; }
info() { printf 'INFO     %-5s %s\n' "$1" "$2"; }
miss() { printf 'MISSING  %-5s %s\n         owner: %s\n' "$1" "$2" "$3"; missing=$((missing + 1)); }
need_file() { # id path what owner
	if [ -e "$2" ]; then ok "$1" "$3 ($2)"; else miss "$1" "$3: $2 not found" "$4"; fi
}
need_cmd() { # id cmd owner
	if command -v "$2" >/dev/null 2>&1; then ok "$1" "$2 = $(command -v "$2")"; else miss "$1" "command $2 not found" "$3"; fi
}

# =====================================================================================
dryrun() {
	echo "== host =="
	need_cmd H01 qemu-system-x86_64 "host setup"
	need_cmd H02 python3.12 "host setup"
	need_cmd H03 ssh "host setup"
	need_file H04 "$FAIR_SLOT" "guest-slot queue" "dq-guest-slots owner"
	free=$(df -g /usr/obj 2>/dev/null | awk 'NR==2 {print $4}')
	if [ "${free:-0}" -ge "$MIN_FREE_GB" ] 2>/dev/null; then ok H05 "free space on /usr/obj ${free} GiB >= $MIN_FREE_GB"
	else miss H05 "free space on /usr/obj ${free:-?} GiB < $MIN_FREE_GB (fair-slot refuses below 20; worker copy 12 GiB + CP overlay + evidence)" "cleanup (owner decides what)"; fi
	load=$(uptime | sed 's/.*load averages*: *//' | cut -d, -f1 | cut -d. -f1)
	if [ "${load:-99}" -le "$HOST_LOAD_MAX" ]; then ok H06 "host load ${load} <= $HOST_LOAD_MAX"
	else info H06 "host load ${load} > $HOST_LOAD_MAX now: a run started now would be 'load-limited' and not count (design 6.3)"; fi
	for p in $CP_SSH_PORT $CP_LINK_PORT $WORKER_SSH_PORT 5000; do
		if sockstat -4l 2>/dev/null | grep -q "[.:]$p "; then info H07 "TCP port $p is already listening on the host (another lane's lab?); choose other ports via the *_PORT variables"; fi
	done

	echo "== ports (tooling and E5 branches) =="
	need_file P01 "$TOOLS/join-worker.py" "one-command join tool (run 29)" "ports k8s/worker-builders"
	need_file P02 "$TOOLS/build-worker.py" "worker image builder" "ports k8s/worker-builders"
	need_file P03 "$TOOLS/native-pf-phases.py" "PF/CNI phases used by the join" "ports k8s/worker-builders"
	need_file P10 "$TOOLS/worker_image_provenance.py" "worker image and package-set provenance verifier" "ports worker-image lane"
	if [ -d "$PORTS/.git" ] || [ -f "$PORTS/.git" ]; then
		if git -C "$PORTS" merge-base --is-ancestor "$E51_TIP" HEAD 2>/dev/null; then ok P04 "ports worktree $PORTS contains k8s/e5-1 tip $E51_TIP"
		else miss P04 "ports worktree $PORTS does not contain $E51_TIP" "ports e5-1 lane"; fi
		if git -C "$PORTS" merge-base --is-ancestor "$E52_TIP" HEAD 2>/dev/null; then ok P05 "ports worktree contains k8s/e5-2 tip $E52_TIP"
		else miss P05 "ports worktree does not contain k8s/e5-2 tip $E52_TIP (E5-2 pod quota, label 5bsd.io/cpu-quota-nested, env gate)" "ports e5-2 lane"; fi
		if git -C "$PORTS" merge-base --is-ancestor e362d3b7e62 HEAD 2>/dev/null; then ok P06 "join tooling commit e362d3b7e62 (bounded API retries, failed stage) is in the worktree"
		else miss P06 "join tooling e362d3b7e62 not in $PORTS" "ports lanes (merge k8s/worker-builders)"; fi
	else
		miss P04 "no ports worktree at $PORTS" "ports e5-2 lane"
	fi
	need_file P07 "$E51_GREEN" "lane marker: k8s/e5-1 gates green (CRI-O, kubelet, ocijail guest suites, mutations)" "ports E5-1 qualification"
	need_file P08 "$E52_GREEN" "lane marker: k8s/e5-2 gates green" "ports E5-2 qualification"
	if [ "$PROFILE" = combined ]; then
		need_file P09 "$E53_GREEN" "lane marker: E5-3 CRI-O/ocijail memory, OOM and rollback tests green for this candidate" "ports E5-3 qualification"
		if [ -f "$E4A_GREEN" ] && [ -f "$BASE_SOURCE_HEAD_FILE" ]; then
			e4a_head=$(head -1 "$E4A_GREEN"); bh=$(head -1 "$BASE_SOURCE_HEAD_FILE")
			if git -C "$SRC" cat-file -e "$e4a_head^{commit}" 2>/dev/null && git -C "$SRC" merge-base --is-ancestor "$e4a_head" "$bh" 2>/dev/null; then ok K04 "E4a guest/WITNESS/OOM evidence at $e4a_head is included in base source $bh"
			else miss K04 "E4A_GREEN first line must be an E4a commit included in BASE_SOURCE_HEAD" "kernel E4a qualification and base-build lane"; fi
		else miss K04 "E4a-1a/1b guest and WITNESS evidence, including own-domain mem_oomerr, plus source commit in BASE_SOURCE_HEAD" "kernel E4a qualification"; fi
	else
		info P09 "profile cpu: E5-3 and E4a markers not required (no memory gate or pod)"
	fi

	echo "== kernel and base repository =="
	if git -C "$SRC" cat-file -e "$KERNEL_E2N^{commit}" 2>/dev/null; then ok K01 "E2N merge $KERNEL_E2N exists in $SRC (read-only check)"; else miss K01 "$KERNEL_E2N not in $SRC" "kernel lane"; fi
	if [ -f "$BASE_SOURCE_HEAD_FILE" ]; then
		bh=$(head -1 "$BASE_SOURCE_HEAD_FILE")
		if git -C "$SRC" merge-base --is-ancestor "$KERNEL_E2N" "$bh" 2>/dev/null; then ok K02 "base repository was built from $bh, which contains E1/E2/E2N ($KERNEL_E2N)"
		else miss K02 "base repository source $bh does not contain $KERNEL_E2N" "base-build lane (build-bsd packages --candidate-publication)"; fi
	else
		miss K02 "$BASE_SOURCE_HEAD_FILE: no base package repository built from dev >= $KERNEL_E2N is recorded (the existing snapshots 16.snap20261207112828 and 16.0.qual.20261214 pre-date E2N)" "base-build lane (build-bsd packages --candidate-publication --incremental, GENERIC kernel)"
	fi
	need_file K03 "$BASE_PROVENANCE" "base repository system-packages-provenance.json (PASS) for build-worker.py --base-repository-provenance" "base-build lane"

	echo "== worker packages and image =="
	if [ -f "$PACKAGE_SET_RESULT" ] && python3.12 - "$PACKAGE_SET_RESULT" "$want_ocijail" "$want_crio" "$want_kubelet" <<'PY' >/dev/null 2>&1
import json,sys
r=json.load(open(sys.argv[1]))
if r.get('result') != 'OFFLINE_PACKAGE_SET_PREPARED': raise SystemExit(1)
pkgs={p.get('name'):p.get('version','') for p in r.get('packages',[])}
raise SystemExit(0 if pkgs.get('ocijail','').endswith(sys.argv[2]) and pkgs.get('cri-o','').endswith(sys.argv[3]) and pkgs.get('kubelet','').endswith(sys.argv[4]) else 1)
PY
	then ok W01 "prepared package set includes ocijail $want_ocijail, CRI-O $want_crio and kubelet $want_kubelet (profile $PROFILE)"
	else miss W01 "package-set result $PACKAGE_SET_RESULT is absent, invalid, or stale (profile $PROFILE needs ocijail $want_ocijail, CRI-O $want_crio and kubelet $want_kubelet)" "ports package-set qualification"; fi
	for spec in "ocijail-*$want_ocijail.pkg:ocijail $want_ocijail" "cri-o-*$want_crio.pkg:cri-o $want_crio" "kubelet-*$want_kubelet.pkg:kubelet $want_kubelet (E5-2 resource labels and pod quota gate)"; do
		g=${spec%%:*}; d=${spec#*:}
		if ls "$PKGDIR"/$g >/dev/null 2>&1; then ok W02 "$d: $(ls "$PKGDIR"/$g | head -1)"
		else miss W02 "package $d not found as $PKGDIR/$g" "ports e5-2 lane via build-{ocijail,crio,kubelet}-package.py (heavy-build queue)"; fi
	done
	bh=$(head -1 "$BASE_SOURCE_HEAD_FILE" 2>/dev/null)
	if worker_check=$(python3.12 "$TOOLS/worker_image_provenance.py" \
	    --work "$WORKER_DIR" --package-set-result "$PACKAGE_SET_RESULT" \
	    --base-repository-provenance "$BASE_PROVENANCE" \
	    --package-dir "$PKGDIR" \
	    --require-revision "ocijail=$want_ocijail" --require-revision "cri-o=$want_crio" \
	    --require-revision "kubelet=$want_kubelet" \
	    --base-source-commit "$bh" 2>&1); then
		ok W03 "worker image and builder inputs bind current package set/base: $worker_check"
	else miss W03 "$worker_check" "worker-image lane (rebuild from current packages and base)"; fi
	need_file W05 "$WORKER_DIR/inputs.json" "worker launch inputs (run-worker.py)" "worker-image lane"
	need_file W06 "$WORKER_KEY" "worker root ssh key" "existing (run 23)"
	need_file W07 "$PF_SAMPLE" "PF sample used by the join (run 24 cni-gen)" "existing (run 24)"

	echo "== control plane =="
	need_file C01 "$CP_DIR/guest.qcow2" "Linux control plane disk (run 24b, fixups of run 29 applied)" "existing; keep a copy before the run"
	need_file C02 "$CP_DIR/id_ed25519" "control plane ssh key (tester@)" "existing"
	need_file C03 "$CP_DIR/known_hosts" "control plane known_hosts" "existing"
	if ps -axo command 2>/dev/null | grep -F "$CP_DIR" | grep -v grep | grep -q qemu; then info C04 "a control-plane qemu for $CP_DIR is running; the run reuses it only if its API holds readyz for 3 minutes"
	else info C04 "control plane not running: the run starts it with cp stage ($CP_CPUS vCPUs, link port $CP_LINK_PORT)"; fi

	echo "== workload images and the negative control =="
	if [ -n "$BURNER_IMAGE" ]; then ok I01 "BURNER_IMAGE=$BURNER_IMAGE"; else miss I01 "BURNER_IMAGE is empty: no digest-pinned native-burner image was selected" "new work: image builder derived from build-probe-images.py (C static burner, --threads N)"; fi
	if [ -f "$REGISTRY_SCRIPT" ] && grep -q "native-burner" "$REGISTRY_SCRIPT" && grep -q "${BURNER_IMAGE##*@sha256:}" "$REGISTRY_SCRIPT"; then ok I02 "fixture registry pins the selected native-burner digest ($REGISTRY_SCRIPT)"
	else miss I02 "$REGISTRY_SCRIPT does not list 5bsd/native-burner (probe-registry.py hardcodes three images)" "same work as I01 (copy of run29/probe-registry.py with the new catalog entry)"; fi
	need_file I05 "$REGISTRY_HOLD_SCRIPT" "read-only registry and reverse-tunnel holder" "existing run 29 registry tooling"
	need_file I03 "$OCIJAIL_MUT" "ocijail-mut: ocijail $want_ocijail built with OCIJAIL_TEST_SKIP_RDOM_POLICY (enforcement off, validation kept)" "ports qualification (build-ocijail-package.py mutation build)"
	manifests_needed="limits-cpu neighbour-unlimited requests-only pod-level two-ctr-mixed"
	[ "$PROFILE" = combined ] && manifests_needed="$manifests_needed limits-cpu-memory"
	for m in $manifests_needed; do
		need_file I04 "$MANIFESTS/$m.yaml" "pod manifest $m" "this task (generated by 'prepare')"
	done
	echo
	if [ "$missing" -eq 0 ]; then echo "DRYRUN: 0 missing"; else echo "DRYRUN: $missing missing"; fi
	[ "$missing" -eq 0 ]
}

# =====================================================================================
# manifests: written once by `prepare` (idempotent, plain files, no cluster access)
prepare() {
	mkdir -p "$MANIFESTS" || return 1
	img=${BURNER_IMAGE:-127.0.0.1:5000/5bsd/native-burner@sha256:REPLACE_WITH_DIGEST}
	hdr() { cat <<EOF
apiVersion: v1
kind: Pod
metadata:
  name: $1
  namespace: $NS
  labels: {app: $1, suite: limits-e2e}
spec:
  restartPolicy: Never
  nodeSelector: {kubernetes.io/os: freebsd${2:+, 5bsd.io/cpu-quota-nested: enforced}${3:+, 5bsd.io/memory-limit: enforced-swap-backed}}
  tolerations: [{key: 5bsd.io/os, operator: Equal, value: freebsd, effect: NoSchedule}]
EOF
	}
	{ hdr limits-cpu
	  cat <<EOF
  containers:
  - name: burner
    image: $img
    args: ["--threads", "4"]
    resources:
      requests: {cpu: 100m}
      limits: {cpu: ${QUOTA_MILLI}m}
EOF
	} > "$MANIFESTS/limits-cpu.yaml"
	{ hdr neighbour-unlimited
	  cat <<EOF
  containers:
  - name: burner
    image: $img
    args: ["--threads", "1"]
EOF
	} > "$MANIFESTS/neighbour-unlimited.yaml"
	{ hdr requests-only
	  cat <<EOF
  containers:
  - name: burner
    image: $img
    args: ["--threads", "1"]
    resources:
      requests: {cpu: 250m}
EOF
	} > "$MANIFESTS/requests-only.yaml"
	# E5-2: pod-level limit.  Needs the kubelet gate PodLevelResources (see the runbook) and the nested label.
	{ hdr pod-level nested
	  cat <<EOF
  resources:
    limits: {cpu: "1"}
  containers:
  - name: a
    image: $img
    args: ["--threads", "2"]
  - name: b
    image: $img
    args: ["--threads", "2"]
EOF
	} > "$MANIFESTS/pod-level.yaml"
	# mixed: one container limited, one not, no pod-level resources -> the pod domain must stay unlimited
	{ hdr two-ctr-mixed
	  cat <<EOF
  containers:
  - name: limited
    image: $img
    args: ["--threads", "2"]
    resources:
      limits: {cpu: 300m}
  - name: free
    image: $img
    args: ["--threads", "1"]
EOF
	} > "$MANIFESTS/two-ctr-mixed.yaml"
	# E5-3 combined pod: equal requests and limits make it Guaranteed.  The
	# burner exceeds the hard anonymous-memory ceiling while also exercising
	# CPU quota; memory/OOM evidence is collected separately from CPU windows.
	{ hdr limits-cpu-memory nested memory
	  cat <<EOF
  containers:
  - name: burner
    image: $img
    args: ["--threads", "4", "--memory-mib", "256", "--memory-kind", "anon", "--memory-delay-ms", "15000"]
    resources:
      requests: {cpu: ${QUOTA_MILLI}m, memory: 128Mi}
      limits: {cpu: ${QUOTA_MILLI}m, memory: 128Mi}
EOF
	} > "$MANIFESTS/limits-cpu-memory.yaml"
	for m in limits-cpu neighbour-unlimited requests-only pod-level two-ctr-mixed limits-cpu-memory; do
		selectors=$(grep -c '^  nodeSelector:' "$MANIFESTS/$m.yaml") || return 1
		[ "$selectors" -eq 1 ] || { echo "prepare: $m must have exactly one nodeSelector" >&2; return 1; }
	done
	grep -Fq '5bsd.io/cpu-quota-nested: enforced' "$MANIFESTS/pod-level.yaml" || {
		echo "prepare: pod-level must select an enforced nested-quota node" >&2
		return 1
	}
	grep -Fq '5bsd.io/memory-limit: enforced-swap-backed' "$MANIFESTS/limits-cpu-memory.yaml" || {
		echo "prepare: combined memory pod must select a memory-enforced node" >&2
		return 1
	}
	echo "wrote $MANIFESTS/{limits-cpu,neighbour-unlimited,requests-only,pod-level,two-ctr-mixed,limits-cpu-memory}.yaml (image $img)"
}

# =====================================================================================
# ---- helpers used only by `run` -------------------------------------------------------
cpssh() { ssh -o BatchMode=yes -o ConnectTimeout=240 -o ServerAliveInterval=60 -o ServerAliveCountMax=10 \
	-o UserKnownHostsFile="$CP_DIR/known_hosts" -i "$CP_DIR/id_ed25519" -p "$CP_SSH_PORT" tester@127.0.0.1 "$@"; }
K() { cpssh "sudo kubectl $*"; }
wssh() { ssh -o BatchMode=yes -o ConnectTimeout=60 -o UserKnownHostsFile="$WORKER_DIR/known_hosts" \
	-o StrictHostKeyChecking=yes -i "$WORKER_KEY" -p "$WORKER_SSH_PORT" root@127.0.0.1 "$@"; }
say() { printf '%s %s\n' "$(date -u +%H:%M:%S)" "$*" | tee -a "$E/progress.log"; }
verdict() { # name PASS|FAIL detail
	printf 'LIMITS_E2E_%s=%s %s\n' "$1" "$2" "$3" | tee -a "$E/verdicts.txt"
	[ "$2" = PASS ] || FAILED=$((FAILED + 1))
}
ge() { awk -v a="$1" -v b="$2" 'BEGIN { exit !(a >= b) }'; }
le() { awk -v a="$1" -v b="$2" 'BEGIN { exit !(a <= b) }'; }

# busy CPUs of the whole worker over $1 seconds, from kern.cp_time (independent of rdom), and
# the domain's own usage_ns rate for sandbox/container id $2 (optional).  Sets RB (busy CPUs) and RU.
mrate() { # seconds [ocijail-id [--pod]]
	n=$(wssh 'sysctl -n hw.ncpu')
	c1=$(wssh 'sysctl -n kern.cp_time'); u1=; [ -n "$2" ] && u1=$(domfield "$2" usage_ns $3); t1=$(date +%s)
	sleep "$1"
	c2=$(wssh 'sysctl -n kern.cp_time'); u2=; [ -n "$2" ] && u2=$(domfield "$2" usage_ns $3); t2=$(date +%s)
	RB=$(awk -v a="$c1" -v b="$c2" -v n="$n" 'BEGIN { split(a, x, " "); split(b, y, " "); t = 0; for (i = 1; i <= 5; i++) t += y[i] - x[i]; busy = t - (y[5] - x[5]); printf "%.3f", n * busy / t }')
	RU=; [ -n "$2" ] && RU=$(awk -v a="${u1:-0}" -v b="${u2:-0}" -v t=$((t2 - t1)) 'BEGIN { printf "%.3f", (b - a) / (t * 1e9) }')
}
oc() { wssh "ocijail --root $OCIJAIL_ROOT $*"; }
domfield() { # id field [--pod]
	oc "resources $3 $1" 2>&1 | grep -o "\"$2\":[-0-9a-z.]*" | head -1 | cut -d: -f2
}
sandbox_id() { wssh "crictl --runtime-endpoint $CRICTL_ENDPOINT pods --name '^$1\$' -q" | head -1; }
container_id() { wssh "crictl --runtime-endpoint $CRICTL_ENDPOINT ps --pod $1 -q" | head -1; }

stage_cp() {
	say "cp: start the control plane (fair slot, $CP_CPUS vCPUs); archive its serial log first"
	[ -f "$CP_DIR/serial.log" ] && mv "$CP_DIR/serial.log" "$CP_DIR/serial.log.$RUN"
	( cd "$TOOLS" && NSLOTS=$NSLOTS nohup sh "$FAIR_SLOT" python3.12 run-linux-control-plane.py \
		--work "$CP_DIR" --ssh-port "$CP_SSH_PORT" --worker-link-port "$CP_LINK_PORT" --cpus "$CP_CPUS" > "$E/cp.log" 2>&1 & echo $! > "$E/cp.launcher.pid" )
	# readyz held for 3 minutes (run 29 lesson: a single ok proves nothing; rbac poststarthook may stay [-] but kubectl works)
	end=$(( $(date +%s) + 2400 )); held=0
	while [ "$(date +%s)" -lt "$end" ]; do
		if [ "$(cpssh 'sudo kubectl get --raw=/readyz' 2>/dev/null)" = ok ]; then
			held=1; i=0
			while [ $i -lt 6 ]; do sleep 30; [ "$(cpssh 'sudo kubectl get --raw=/readyz' 2>/dev/null)" = ok ] || { held=0; break; }; i=$((i + 1)); done
			[ $held = 1 ] && break
		fi
		sleep 20
	done
	[ $held = 1 ] && say "cp: API held readyz 3 min" || { say "cp: API never held (host load?); run is load-limited, stop"; return 1; }
}
stage_worker() {
	say "worker: boot the new image (2 vCPU / 2 GiB fixed by run-worker.py; fair slot)"
	[ -f "$WORKER_DIR/serial.log" ] && mv "$WORKER_DIR/serial.log" "$WORKER_DIR/serial.log.$RUN"
	( cd "$TOOLS" && NSLOTS=$NSLOTS nohup sh "$FAIR_SLOT" python3.12 run-worker.py --work "$WORKER_DIR" \
		--ssh-port "$WORKER_SSH_PORT" --control-plane-link-port "$CP_LINK_PORT" > "$E/worker.log" 2>&1 & echo $! > "$E/worker.launcher.pid" )
	n=0; until wssh true 2>/dev/null; do n=$((n + 1)); [ $n -gt 90 ] && { say "worker: ssh never came up"; return 1; }; sleep 10; done
	wssh 'uname -a; sysctl kern.rdom.features kern.rdom.count; sysctl -n hw.ncpu; swapinfo' | tee "$E/worker-boot.txt"
	wssh 'swapoff -a' >/dev/null 2>&1; wssh 'swapinfo' >> "$E/worker-boot.txt"
}
stage_registry() {
	say "registry: fixture registry + reverse tunnel (holder keeps it until its fifo writer is killed)"
	cp "$REGISTRY_SCRIPT" "$W/registry/probe-registry.py" || { say "registry: cannot stage the E5-3 burner catalog"; return 1; }
	cat > "$E/hold.sh" <<EOF
#!/bin/sh
D=$E
cd \$D
sleep 2000000 > \$D/hold.fifo &
echo \$! > \$D/hold.writer.pid
exec python3.12 $REGISTRY_HOLD_SCRIPT --ssh-port $WORKER_SSH_PORT --guest-port 5000 \\
  --key $WORKER_KEY --known-hosts $WORKER_DIR/known_hosts < \$D/hold.fifo > \$D/hold.out 2> \$D/hold.err
EOF
	nohup sh "$E/hold.sh" >/dev/null 2>&1 &
	n=0; until grep -q REGISTRY_TUNNEL_READY "$E/hold.out" 2>/dev/null; do n=$((n + 1)); [ $n -gt 30 ] && { say "registry: not ready"; return 1; }; sleep 5; done
}
stage_join() {
	say "join: ONE join-worker.py command (run 28/29 form)"
	rm -rf "$E/join"
	psha=$(wssh 'sha256 -q /usr/local/bin/kube-proxy' 2>/dev/null)
	( cd "$TOOLS" && python3.12 join-worker.py --control-plane "$CP_DIR" --worker "$WORKER_DIR" --worker-key "$WORKER_KEY" \
		--work "$E/join" --control-plane-port "$CP_SSH_PORT" --worker-port "$WORKER_SSH_PORT" \
		--api-endpoint "$CP_IP:6443" --node-ip "$WORKER_IP" --node-name "$WORKER_NAME" \
		--pf-sample "$PF_SAMPLE" --worker-hostname "$WORKER_NAME" --cni-supernet "$CNI_SUPERNET" \
		--loopback-registry --cp-pod-route --kube-proxy ${psha:+--kube-proxy-sha256 $psha} ) | tee "$E/join.out"
	grep -q JOIN_AND_KUBELET_START_PASS "$E/join/result.json" 2>/dev/null || { say "join: no PASS (result.json names the failed stage)"; return 1; }
}
stage_gate() {
	say "gate: node-side feature checks before any pod"
	gate_failures=$FAILED
	{
		echo "--- kern.rdom.features (want CPU bits 0x1/0x8 and memory bit 0x4: 13 or more)"; wssh 'sysctl -n kern.rdom.features'
		echo "--- ocijail features / rdom check"; wssh 'ocijail features; ocijail rdom check'
		echo "--- kubelet-rdom-labels CPU and memory output"; wssh '/usr/local/libexec/5bsd/kubelet-rdom-labels'; wssh '/usr/local/libexec/5bsd/kubelet-rdom-labels --pod-quota'; wssh '/usr/local/libexec/5bsd/kubelet-rdom-labels --pod-memory'
		echo "--- kubelet environment gates"; wssh 'ps -axeww | grep "[k]ubelet" | tr " " "\n" | grep -E "KUBELET_FREEBSD_POD_(CPU_QUOTA|MEMORY_LIMIT)=" | sort -u'
		echo "--- node labels"; K "get node $WORKER_NAME --show-labels"
		echo "--- swap"; wssh 'swapinfo'
	} > "$E/gate.txt" 2>&1
	bits=$(wssh 'sysctl -n kern.rdom.features'); [ $((bits & want_bits)) -eq $want_bits ] && verdict G_KERNEL_BITS PASS "features=$bits includes mask $want_bits (profile $PROFILE)" || verdict G_KERNEL_BITS FAIL "features=$bits (profile $PROFILE needs mask $want_bits)"
	features=$(wssh 'ocijail features' 2>/dev/null)
	if printf '%s\n' "$features" | grep -q 'cpu.quota' && printf '%s\n' "$features" | grep -q 'cpu.nested' &&
	    { [ "$PROFILE" = cpu ] || printf '%s\n' "$features" | grep -q 'memory.limit'; }; then
		verdict G_RUNTIME_FEATURES PASS "ocijail exposes cpu.quota, cpu.nested and memory.limit"
	else
		verdict G_RUNTIME_FEATURES FAIL "ocijail features missing cpu.quota, cpu.nested or memory.limit"
	fi
	rdom_check=$(wssh 'ocijail rdom check' 2>/dev/null)
	if printf '%s\n' "$rdom_check" | grep -qx 'ok=1' &&
	    printf '%s\n' "$rdom_check" | grep -qx "kernel_features=$bits" &&
	    printf '%s\n' "$rdom_check" | grep -q 'cpu.quota' && printf '%s\n' "$rdom_check" | grep -q 'cpu.nested' &&
	    { [ "$PROFILE" = cpu ] || printf '%s\n' "$rdom_check" | grep -q 'memory.limit'; }; then
		verdict G_RUNTIME_KERNEL_CHECK PASS "ok=1, kernel_features=$bits, CPU quota/nesting and memory enforcement"
	else
		verdict G_RUNTIME_KERNEL_CHECK FAIL "see gate.txt (expected ok=1, kernel_features=$bits, CPU quota/nesting and memory enforcement)"
	fi
	[ "$(wssh '/usr/local/libexec/5bsd/kubelet-rdom-labels --pod-quota' 2>/dev/null)" = 1 ] && verdict G_POD_QUOTA_CHECK PASS "kubelet-rdom-labels --pod-quota = 1" || verdict G_POD_QUOTA_CHECK FAIL "see gate.txt"
	grep -q "KUBELET_FREEBSD_POD_CPU_QUOTA=1" "$E/gate.txt" && verdict G_ENV_GATE PASS "kubelet runs with KUBELET_FREEBSD_POD_CPU_QUOTA=1" || verdict G_ENV_GATE FAIL "env gate not 1"
	if grep -q '5bsd.io/cpu-quota=enforced' "$E/gate.txt" && grep -q '5bsd.io/cpu-quota-nested=enforced' "$E/gate.txt" && grep -q '5bsd.io/cpu-weight=none' "$E/gate.txt"; then
		verdict G_NODE_LABELS PASS "cpu-quota=enforced, cpu-quota-nested=enforced, cpu-weight=none"
	else
		verdict G_NODE_LABELS FAIL "expected quota, nested-quota and cpu-weight labels; see gate.txt"
	fi
	if [ "$PROFILE" = combined ]; then
		grep -q '5bsd.io/memory-limit=enforced-swap-backed' "$E/gate.txt" && verdict G_MEMORY_LABEL PASS "memory-limit=enforced-swap-backed" || verdict G_MEMORY_LABEL FAIL "memory enforcement label absent; see gate.txt"
		# E5-3 review 2 L-1: the pod memory limit reaches the pod domain only with
		# the kubelet's gate (K12); without it every J_ verdict could pass while
		# the pod domain stays unlimited.
		[ "$(wssh '/usr/local/libexec/5bsd/kubelet-rdom-labels --pod-memory' 2>/dev/null)" = 1 ] && verdict G_POD_MEMORY_CHECK PASS "kubelet-rdom-labels --pod-memory = 1" || verdict G_POD_MEMORY_CHECK FAIL "see gate.txt"
		grep -q "KUBELET_FREEBSD_POD_MEMORY_LIMIT=1" "$E/gate.txt" && verdict G_POD_MEMORY_ENV PASS "kubelet runs with KUBELET_FREEBSD_POD_MEMORY_LIMIT=1" || verdict G_POD_MEMORY_ENV FAIL "pod memory gate not 1"
	fi
	[ -z "$(wssh 'swapinfo | tail -n +2')" ] && verdict G_SWAP_OFF PASS "no swap device active" || verdict G_SWAP_OFF FAIL "swap active"
	if K "apply --dry-run=server -f -" < "$MANIFESTS/pod-level.yaml" > "$E/pod-level-preflight.log" 2>&1; then
		verdict G_POD_LEVEL_API PASS "API server accepts PodLevelResources manifest"
	else
		verdict G_POD_LEVEL_API FAIL "API server rejected pod-level manifest; see pod-level-preflight.log"
	fi
	if [ -z "$OCIJAIL_ROOT" ]; then
		OCIJAIL_ROOT=$(wssh 'ps -axww -o command | sed -n "s/.*ocijail.* --root \([^ ]*\).*/\1/p" | head -1')
		[ -n "$OCIJAIL_ROOT" ] || OCIJAIL_ROOT=$(wssh 'for d in /run/ocijail /var/run/ocijail /var/run/crio/ocijail /var/lib/ocijail; do [ -d $d ] && echo $d && break; done')
		say "gate: OCIJAIL_ROOT=$OCIJAIL_ROOT (set it explicitly if empty)"; echo "$OCIJAIL_ROOT" > "$E/ocijail-root"
	fi
	[ "$FAILED" -eq "$gate_failures" ] || { say "gate failed; refusing to create workload pods"; return 1; }
}
apply() { # manifest ; also server-side dry run first
	K "apply --dry-run=server -f -" < "$MANIFESTS/$1.yaml" >> "$E/apply-$1.log" 2>&1 || return 1
	K "apply -f -" < "$MANIFESTS/$1.yaml" >> "$E/apply-$1.log" 2>&1
}
wait_running() { # pod seconds [poll interval]
	interval=${3:-10}
	end=$(( $(date +%s) + $2 ))
	while [ "$(date +%s)" -lt "$end" ]; do
		[ "$(K "-n $NS get pod $1 -o jsonpath='{.status.phase}'" 2>/dev/null)" = Running ] && return 0; sleep "$interval"
	done; return 1
}
wait_terminated() { # pod seconds
	end=$(( $(date +%s) + $2 ))
	while [ "$(date +%s)" -lt "$end" ]; do
		reason=$(K "-n $NS get pod $1 -o jsonpath='{.status.containerStatuses[0].state.terminated.reason}'" 2>/dev/null)
		[ -n "$reason" ] && { printf '%s' "$reason"; return 0; }
		sleep 2
	done
	return 1
}
stage_pods() {
	say "pods: baseline, then the limited pod ALONE (window ${WINDOW}s)"
	K "create namespace $NS" >/dev/null 2>&1
	base_count=$(wssh 'sysctl -n kern.rdom.count'); echo "rdom baseline count $base_count" >> "$E/leak.txt"
	mrate 30; BASE_IDLE=$RB; say "idle busy CPUs: $BASE_IDLE"
	apply limits-cpu && wait_running limits-cpu 300 || { verdict A_LIMITED_ADMITTED FAIL "limits-cpu not Running"; return 1; }
	verdict A_LIMITED_ADMITTED PASS "limits-cpu Running"
	sb=$(sandbox_id limits-cpu); ct=$(container_id "$sb"); echo "$sb $ct" > "$E/limits-cpu.ids"
	{ oc "resources $ct"; oc "resources --pod $sb"; } > "$E/limits-cpu.resources.before" 2>&1
	sleep 10
	mrate "$WINDOW" "$ct"; ALONE_RB=$RB; ALONE_RU=$RU
	{ oc "resources $ct"; oc "resources --pod $sb"; } > "$E/limits-cpu.resources.after" 2>&1
	thr=$(domfield "$ct" nr_throttled)
	echo "limits-cpu alone: busy=$ALONE_RB domain=$ALONE_RU nr_throttled=$thr quota_us=$(domfield "$ct" quota_us)" | tee -a "$E/readings.txt"
	[ "$(domfield "$ct" quota_us)" = $((QUOTA_MILLI * 100)) ] && verdict B_READBACK_QUOTA PASS "container quota_us=$((QUOTA_MILLI * 100)) period 100000" || verdict B_READBACK_QUOTA FAIL "$(domfield "$ct" quota_us)"
	want_hi=$(awk -v q=$QUOTA_MILLI -v i="$BASE_IDLE" 'BEGIN { printf "%.3f", q / 1000 + 0.15 + i }')
	le "$ALONE_RB" "$want_hi" && ge "$ALONE_RU" 0.35 && le "$ALONE_RU" 0.65 \
		&& verdict C_THROTTLED_RATE PASS "worker busy $ALONE_RB <= $want_hi (0.${QUOTA_MILLI}+0.15+idle), domain rate $ALONE_RU in [0.35,0.65], 4 spinners on $(wssh 'sysctl -n hw.ncpu') CPUs" \
		|| verdict C_THROTTLED_RATE FAIL "busy $ALONE_RB (limit $want_hi) domain $ALONE_RU"
	[ "${thr:-0}" -gt 0 ] 2>/dev/null && verdict D_NR_THROTTLED PASS "nr_throttled=$thr" || verdict D_NR_THROTTLED FAIL "nr_throttled=$thr"

	say "pods: add the unlimited neighbour (1 spinner); the limited pod must stay capped, the neighbour must keep its CPU"
	apply neighbour-unlimited && wait_running neighbour-unlimited 300 || { verdict E_NEIGHBOUR FAIL "neighbour not Running"; return 1; }
	nsb=$(sandbox_id neighbour-unlimited); nct=$(container_id "$nsb")
	sleep 10; mrate "$WINDOW" "$ct"; BOTH_RB=$RB; BOTH_RU=$RU
	echo "both pods: busy=$BOTH_RB limited-domain=$BOTH_RU (neighbour expected ~1.0, total ~ 0.5+1.0+idle)" | tee -a "$E/readings.txt"
	nbr=$(awk -v t="$BOTH_RB" -v l="$BOTH_RU" -v i="$BASE_IDLE" 'BEGIN { printf "%.3f", t - l - i }')
	le "$BOTH_RU" 0.65 && verdict E_LIMITED_STILL_CAPPED_WITH_NEIGHBOUR PASS "limited rate $BOTH_RU <= 0.65" || verdict E_LIMITED_STILL_CAPPED_WITH_NEIGHBOUR FAIL "limited rate $BOTH_RU"
	ge "$nbr" 0.9 && verdict E_NEIGHBOUR_KEEPS_90PCT PASS "neighbour ~$nbr CPUs >= 0.9 of its solo 1.0 (derived: busy - limited - idle)" || verdict E_NEIGHBOUR_KEEPS_90PCT FAIL "neighbour ~$nbr"

	say "pods: requests-only pod (admission-only event, not throttled)"
	K "delete pod neighbour-unlimited -n $NS --wait=true" >/dev/null 2>&1
	apply requests-only && wait_running requests-only 300 && verdict F_REQUESTS_ONLY_RUNNING PASS "requests.cpu 250m, no limit: Running" || verdict F_REQUESTS_ONLY_RUNNING FAIL "not Running"
	K "-n $NS get events --field-selector involvedObject.name=requests-only -o custom-columns=REASON:.reason,MSG:.message" > "$E/requests-only.events" 2>&1
	event_count=$(grep -c CPURequestAdmissionOnly "$E/requests-only.events" 2>/dev/null || true)
	[ "$event_count" = 1 ] && verdict F_ADMISSION_ONLY_EVENT PASS "one CPURequestAdmissionOnly event" || verdict F_ADMISSION_ONLY_EVENT FAIL "found $event_count CPURequestAdmissionOnly events; wanted exactly one"
	rsb=$(sandbox_id requests-only); rct=$(container_id "$rsb"); echo "requests-only quota_us=$(domfield "$rct" quota_us)" >> "$E/readings.txt"
	K "delete pod requests-only limits-cpu -n $NS --wait=true" >/dev/null 2>&1

	say "pods: E5-2 pod-level limit (1 CPU for two containers of 2 spinners each)"
	apply pod-level && wait_running pod-level 300 || { verdict H_POD_LEVEL FAIL "pod-level pod not Running (PodLevelResources gate? see the runbook)"; }
	psb=$(sandbox_id pod-level)
	if [ -n "$psb" ]; then
		a=$(container_id "$psb"); sleep 10; mrate "$WINDOW" "$psb" --pod
		echo "pod-level: busy=$RB pod-domain=$RU quota_us=$(domfield "$psb" quota_us --pod)" | tee -a "$E/readings.txt"; oc "resources --pod $psb" > "$E/pod-level.resources" 2>&1
		[ "$(domfield "$psb" quota_us --pod)" = 100000 ] && verdict H_POD_DOMAIN_QUOTA PASS "pod domain quota_us=100000" || verdict H_POD_DOMAIN_QUOTA FAIL "$(domfield "$psb" quota_us --pod)"
		le "$RU" 1.15 && ge "$RU" 0.8 && verdict H_POD_RATE PASS "pod domain rate $RU in [0.8,1.15]" || verdict H_POD_RATE FAIL "rate $RU"
		grep -q '"effective"' "$E/pod-level.resources" && verdict H_EFFECTIVE_REPORTED PASS "cpu.effective named in readback" || verdict H_EFFECTIVE_REPORTED FAIL "no effective level in readback"
	fi
	K "delete pod pod-level -n $NS --wait=true" >/dev/null 2>&1

	say "pods: mixed pod (one limited 300m, one not): the pod domain must be unlimited, the free sibling not throttled"
	apply two-ctr-mixed && wait_running two-ctr-mixed 300 || verdict I_MIXED FAIL "mixed pod not Running"
	msb=$(sandbox_id two-ctr-mixed)
	if [ -n "$msb" ]; then
		sleep 10; mrate "$WINDOW" "$msb" --pod
		echo "mixed: busy=$RB pod-domain-quota_us=$(domfield "$msb" quota_us --pod)" | tee -a "$E/readings.txt"
		[ "$(domfield "$msb" quota_us --pod)" = -1 ] && verdict I_MIXED_POD_UNLIMITED PASS "pod domain quota_us=-1 (declared-all rule)" || verdict I_MIXED_POD_UNLIMITED FAIL "$(domfield "$msb" quota_us --pod)"
		ge "$RB" 1.2 && verdict I_MIXED_SIBLING_NOT_THROTTLED PASS "busy $RB >= 1.2 (free sibling 1 spinner + limited 0.3 +idle)" || verdict I_MIXED_SIBLING_NOT_THROTTLED FAIL "busy $RB"
	fi
	K "delete pod two-ctr-mixed -n $NS --wait=true" >/dev/null 2>&1

	[ "$PROFILE" = combined ] || return 0
	stage_memory_pod
}
stage_memory_pod() {
	say "pods: E5-3 combined CPU+memory limit; the burner waits 15s after readiness so the driver can capture its baseline before OOM"
	apply limits-cpu-memory && wait_running limits-cpu-memory 300 1 || { verdict J_MEMORY_ADMITTED FAIL "combined Guaranteed pod not Running"; return 1; }
	msb=$(sandbox_id limits-cpu-memory); mct=$(container_id "$msb")
	[ -n "$msb" ] && [ -n "$mct" ] || { verdict J_MEMORY_IDS FAIL "sandbox/container id missing"; return 1; }
	oc "resources $mct" > "$E/limits-cpu-memory.resources.before" 2>&1
	mem_limit=$(domfield "$mct" limit); mem_committed=$(domfield "$mct" committed)
	mem_oom_base=$(domfield "$mct" oomerr_baseline)
	[ "$mem_limit" = 134217728 ] && verdict J_MEMORY_LIMIT_READBACK PASS "memory.limit=$mem_limit" || verdict J_MEMORY_LIMIT_READBACK FAIL "memory.limit=$mem_limit wanted 134217728"
	# The pod domain carries the declared-all aggregate (one container: its 128 MiB),
	# the end-to-end proof of review 1 H2 and of the kubelet gate (review 2 L-1).
	oc "resources --pod $msb" > "$E/limits-cpu-memory.pod-resources" 2>&1
	pod_mem_limit=$(domfield "$msb" limit --pod)
	[ "$pod_mem_limit" = 134217728 ] && verdict J_POD_MEMORY_LIMIT_READBACK PASS "pod domain memory.limit=$pod_mem_limit" || verdict J_POD_MEMORY_LIMIT_READBACK FAIL "pod domain memory.limit=$pod_mem_limit wanted 134217728"
	[ "$(domfield "$mct" quota_us)" = $((QUOTA_MILLI * 100)) ] && verdict J_CPU_QUOTA_READBACK PASS "quota_us=$(domfield "$mct" quota_us)" || verdict J_CPU_QUOTA_READBACK FAIL "quota_us=$(domfield "$mct" quota_us)"
	[ "${mem_committed:-0}" -gt 0 ] 2>/dev/null && verdict J_MEMORY_CHARGED PASS "committed=$mem_committed" || verdict J_MEMORY_CHARGED FAIL "committed=$mem_committed"
	# Preserve the CRI view while the process is alive: CRI-O maps the kernel's
	# committed bytes to usageBytes and workingSetBytes when memory enforcement
	# is active. Match this container by ID so another pod cannot satisfy it.
	wssh "crictl --runtime-endpoint $CRICTL_ENDPOINT stats -o json $mct" > "$E/limits-cpu-memory.cri-stats.before.json" 2> "$E/limits-cpu-memory.cri-stats.before.err"
	if python3.12 - "$E/limits-cpu-memory.cri-stats.before.json" "$mct" "$mem_committed" <<'PY'
import json, sys
path, wanted_id, committed = sys.argv[1], sys.argv[2], int(sys.argv[3])
doc = json.load(open(path))
rows = doc.get("stats", [])
matches = [r for r in rows if r.get("attributes", {}).get("id") == wanted_id]
if len(matches) != 1:
    raise SystemExit(f"expected one CRI stats row for {wanted_id}, got {len(matches)}")
mem = matches[0].get("linux", {}).get("memory", {})
usage = mem.get("usageBytes", {}).get("value")
working = mem.get("workingSetBytes", {}).get("value")
if usage is None or working is None or usage != committed or working != committed:
    raise SystemExit(f"CRI committed-memory mismatch: usage={usage}, workingSet={working}, ocijail={committed}")
print(f"CRI usageBytes=workingSetBytes=ocijail committed={committed}")
PY
	then verdict J_CRI_COMMITTED_MEMORY PASS "CRI usageBytes and workingSetBytes match ocijail committed=$mem_committed"
	else verdict J_CRI_COMMITTED_MEMORY FAIL "CRI memory fields missing or differ; see limits-cpu-memory.cri-stats.before.json/.err"
	fi
	K "-n $NS get pod limits-cpu-memory -o json" > "$E/limits-cpu-memory.pod-before.json" 2>&1
	termination=$(wait_terminated limits-cpu-memory 300) || termination=RUNNING_TIMEOUT
	oc "resources $mct" > "$E/limits-cpu-memory.resources.after" 2>&1
	mem_oom=$(domfield "$mct" oomerr); mem_failcnt=$(domfield "$mct" failcnt)
	[ "$termination" = OOMKilled ] && verdict J_MEMORY_OOMKILLED PASS "termination reason=$termination" || verdict J_MEMORY_OOMKILLED FAIL "termination reason=$termination"
	if [ -n "$mem_oom_base" ] && [ -n "$mem_oom" ] && [ "$mem_oom" -gt "$mem_oom_base" ] 2>/dev/null; then
		verdict J_MEMORY_OOMERR PASS "own-domain mem_oomerr $mem_oom_base -> $mem_oom (failcnt=$mem_failcnt)"
	else
		verdict J_MEMORY_OOMERR FAIL "own-domain mem_oomerr baseline=$mem_oom_base current=$mem_oom failcnt=$mem_failcnt"
	fi
	K "-n $NS get pod limits-cpu-memory -o json" > "$E/limits-cpu-memory.pod-after.json" 2>&1
	K "delete pod limits-cpu-memory -n $NS --wait=true" >/dev/null 2>&1
}
stage_mutation() {
	say "mutation: SAME limits-cpu pod with enforcement off (ocijail-mut) must NOT be throttled"
	good=$(wssh 'sha256 -q /usr/local/bin/ocijail'); echo "good ocijail $good" >> "$E/readings.txt"
	scp -q -o UserKnownHostsFile="$WORKER_DIR/known_hosts" -i "$WORKER_KEY" -P "$WORKER_SSH_PORT" "$OCIJAIL_MUT" root@127.0.0.1:/root/ocijail-mut || return 1
	wssh 'cp -p /usr/local/bin/ocijail /root/ocijail.good && install -m 555 /root/ocijail-mut /usr/local/bin/ocijail'
	restore_ocijail_mutation() {
		wssh 'if [ -f /root/ocijail.good ]; then install -m 555 /root/ocijail.good /usr/local/bin/ocijail; fi' >/dev/null 2>&1
	}
	trap restore_ocijail_mutation EXIT HUP INT TERM
	# kubelet-rdom-labels / the CRI-O handshake already ran; the runtime now validates but charges nothing
	apply limits-cpu && wait_running limits-cpu 300 || { verdict M_MUT_RUNNING FAIL "pod not Running on the mutation runtime"; wssh 'install -m 555 /root/ocijail.good /usr/local/bin/ocijail'; return 1; }
	sb=$(sandbox_id limits-cpu); ct=$(container_id "$sb"); sleep 10
	mrate "$WINDOW" "$ct"; MUT_RB=$RB
	echo "MUTATION limits-cpu alone: busy=$MUT_RB readback quota_us=$(domfield "$ct" quota_us) nr_throttled=$(domfield "$ct" nr_throttled)" | tee -a "$E/readings.txt"
	NCPU=$(wssh 'sysctl -n hw.ncpu')
	ge "$MUT_RB" "$(awk -v n="$NCPU" 'BEGIN { printf "%.3f", n * 0.8 }')" && verdict M_MUTATION_NOT_THROTTLED PASS "enforcement off: busy $MUT_RB >= 0.8*$NCPU (the burner takes the machine)" \
		|| verdict M_MUTATION_NOT_THROTTLED FAIL "busy $MUT_RB: the mutation did not change the outcome, so the pass above proves nothing"
	mthr=$(domfield "$ct" nr_throttled); [ "${mthr:-0}" = 0 ] && verdict M_MUTATION_NR_THROTTLED_ZERO PASS "nr_throttled 0 under the mutation" || verdict M_MUTATION_NR_THROTTLED_ZERO FAIL "nr_throttled $mthr"
	K "delete pod limits-cpu -n $NS --wait=true" >/dev/null 2>&1
	wssh 'install -m 555 /root/ocijail.good /usr/local/bin/ocijail'
	[ "$(wssh 'sha256 -q /usr/local/bin/ocijail')" = "$good" ] && verdict M_RESTORED PASS "shipped ocijail restored (sha $good)" || verdict M_RESTORED FAIL "restore failed: the node is no longer the node that was measured"
	trap - EXIT HUP INT TERM
}
stage_cleanup() {
	say "cleanup: no pods, no leaked domains"
	K "delete pods --all -n $NS --wait=true" >/dev/null 2>&1; sleep 15
	left=$(wssh 'sysctl -n kern.rdom.count'); base=$(awk '/baseline count/ {print $4}' "$E/leak.txt")
	runtime_root=1   # the runtime root domain 5bsd-cri is created by the first create and kept by design (guest-e52.sh)
	[ "$left" -le $((base + runtime_root)) ] && verdict Z_NO_DOMAIN_LEAK PASS "kern.rdom.count $left <= baseline $base + runtime root" || verdict Z_NO_DOMAIN_LEAK FAIL "kern.rdom.count $left baseline $base"
	[ "$(wssh 'jls | wc -l')" -le 1 ] && verdict Z_NO_JAILS PASS "no container jails left" || verdict Z_NO_JAILS FAIL "$(wssh 'jls' | head -5)"
}

plan() {
	cat <<EOF
Stages of 'run' (profile $PROFILE, evidence dir $E):
  0 prepare   write $MANIFESTS/*.yaml          (no cluster access)
  1 cp        fair-slot python3.12 run-linux-control-plane.py --work $CP_DIR --ssh-port $CP_SSH_PORT --worker-link-port $CP_LINK_PORT --cpus $CP_CPUS ; wait readyz ok for 3 minutes
  2 worker    fair-slot python3.12 run-worker.py --work $WORKER_DIR --ssh-port $WORKER_SSH_PORT --control-plane-link-port $CP_LINK_PORT ; swapoff -a
  3 registry  hold.sh (fixture registry with 5bsd/native-burner + reverse tunnel to guest :5000)
  4 join      join-worker.py --pf-sample --worker-hostname --cni-supernet $CNI_SUPERNET --loopback-registry --cp-pod-route --kube-proxy   (ONE command)
  5 gate      kern.rdom.features contains 0x1/0x4/0x8, ocijail quota/nested/memory, kubelet pod-quota=1, CPU+memory labels, swap off
  6 pods      CPU quota/neighbour/request/pod-level/mixed cases, then limits-cpu-memory (128 MiB cap, 256 MiB anon burner, OOMKilled + own-domain mem_oomerr)
  7 mutation  swap in E5-3 ocijail-mut, repeat limits-cpu alone, expect NOT throttled, restore the shipped binary
  8 cleanup   delete pods, kern.rdom.count back to baseline
Verdict lines: LIMITS_E2E_<NAME>=PASS|FAIL in $E/verdicts.txt ; final LIMITS_E2E_VERDICT.
EOF
}

case "$mode" in
dry-run|dryrun) dryrun; exit $? ;;
plan) plan; exit 0 ;;
prepare) prepare; exit $? ;;
run|stage) ;;
*) echo "usage: $0 dry-run|plan|prepare|run|stage NAME" >&2; exit 2 ;;
esac

# ---- run -----------------------------------------------------------------------------
[ -e "$E" ] && { echo "refusing to reuse evidence dir $E" >&2; exit 1; }
if [ "$mode" = run ]; then
	dryrun > /tmp/.e2e-dry.$$ 2>&1; st=$?; cat /tmp/.e2e-dry.$$; rm -f /tmp/.e2e-dry.$$
	[ $st -eq 0 ] || { echo "refusing to run: prerequisites missing (see above)" >&2; exit 1; }
fi
mkdir -p "$E" || exit 1
FAILED=0
load=$(uptime | sed 's/.*load averages*: *//' | cut -d, -f1 | cut -d. -f1)
[ "${load:-99}" -le "$HOST_LOAD_MAX" ] || { say "host load $load > $HOST_LOAD_MAX: this run would not count; refusing"; exit 1; }
if [ "$mode" = stage ]; then
	[ -f "$E/ocijail-root" ] && OCIJAIL_ROOT=$(cat "$E/ocijail-root")
	"stage_${2:?stage name}"; exit $?
fi
prepare && stage_cp && stage_worker && stage_registry && stage_join && stage_gate && stage_pods && stage_mutation
stage_cleanup
if [ "$FAILED" -eq 0 ]; then echo "LIMITS_E2E_VERDICT=PASS" | tee -a "$E/verdicts.txt"; exit 0; fi
echo "LIMITS_E2E_VERDICT=FAIL failed=$FAILED" | tee -a "$E/verdicts.txt"; exit 1
