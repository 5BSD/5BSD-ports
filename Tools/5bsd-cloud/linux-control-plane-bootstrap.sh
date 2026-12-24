#!/bin/bash
# Disposable Linux guest only. Never run on the host.
set -euxo pipefail
[ -f /etc/5bsd-cloud-disposable ]
[ "$(uname -s)" = Linux ] && [ "$(id -u)" = 0 ]
systemctl mask --runtime apt-daily.timer apt-daily-upgrade.timer
systemctl stop apt-daily.timer apt-daily-upgrade.timer
apt_service_inactive() {
    local state
    state=$(systemctl show --property=ActiveState --value "$1") || return 1
    case "$state" in inactive|failed) return 0 ;; *) return 1 ;; esac
}
for attempt in $(seq 1 600); do
    if apt_service_inactive apt-daily.service &&
       apt_service_inactive apt-daily-upgrade.service; then
        break
    fi
    [ "$attempt" -lt 600 ] || { echo 'apt-daily did not finish within 10 minutes' >&2; exit 75; }
    sleep 1
done
systemctl mask --runtime apt-daily.service apt-daily-upgrade.service
apt_service_inactive apt-daily.service
apt_service_inactive apt-daily-upgrade.service
role=${1:-control-plane}
case "$role" in
 control-plane) node_ip=172.30.55.1 ;;
 worker) node_ip=172.30.56.2 ;;
 *) exit 64 ;;
esac
node_ip=${2:-$node_ip}
pod_cidr=${3:-10.244.0.0/16}
export DEBIAN_FRONTEND=noninteractive
apt_snapshot=20261203T000000Z
apt_source=/etc/apt/sources.list.d/5bsd-kubernetes-snapshot.sources
apt_lists=/var/lib/apt/lists/5bsd-kubernetes-${apt_snapshot}
apt_cache=/var/cache/apt/5bsd-kubernetes-${apt_snapshot}
apt_archives=${apt_cache}/archives
apt_record=/var/log/5bsd-kubernetes-${apt_snapshot}
mkdir -m 0755 "$apt_record"
mkdir -m 0755 "$apt_lists"
mkdir -m 0755 "$apt_lists/partial"
mkdir -m 0755 "$apt_cache"
mkdir -m 0755 "$apt_archives"
mkdir -m 0755 "$apt_archives/partial"
cat >"$apt_source" <<SOURCES
Types: deb
URIs: http://archive.ubuntu.com/ubuntu
Suites: noble noble-updates
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
Snapshot: ${apt_snapshot}

Types: deb
URIs: http://security.ubuntu.com/ubuntu
Suites: noble-security
Components: main restricted universe multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
Snapshot: ${apt_snapshot}
SOURCES
apt_opts=(-o Dir::Etc::sourcelist="$apt_source" -o Dir::Etc::sourceparts=-
    -o Dir::State::lists="$apt_lists" -o Dir::Cache="$apt_cache"
    -o Dir::Cache::archives="$apt_archives" -o APT::Get::List-Cleanup=0
    -o APT::Update::Error-Mode=any -o Acquire::Retries=3)
apt-get "${apt_opts[@]}" update --snapshot "$apt_snapshot"
for suite in noble noble-updates noble-security; do
    case "$suite" in
        noble) expected=cdb2f31d809f589719a53c6ad15f255b27569c4059542ada282aaa21b8e164b0 ;;
        noble-updates) expected=4aa2de1b3e7d0a78aa11c325374bc6b8c9451ec195c13be2dfa2704f7cddc680 ;;
        noble-security) expected=616e20f7c309fb789c42d0fbd3c54bb981092415912b0b9cf03a58eb94af0deb ;;
    esac
    found=0
    for release in "$apt_lists"/*_InRelease; do
        [ -f "$release" ] || continue
        grep -qx "Suite: $suite" "$release" || continue
        found=$((found + 1))
        actual=$(sha256sum "$release" | awk '{print $1}')
        [ "$actual" = "$expected" ] || { echo "InRelease hash mismatch for $suite" >&2; exit 65; }
    done
    [ "$found" -eq 1 ] || { echo "expected one pinned InRelease for $suite, found $found" >&2; exit 65; }
done
/usr/local/sbin/configure-5bsd-tcg-containerd
apt-get "${apt_opts[@]}" --simulate --no-install-recommends --snapshot "$apt_snapshot" install \
    containerd=2.2.1-0ubuntu1~24.04.4 \
    curl=8.5.0-2ubuntu10.16 \
    ca-certificates=20261130ubuntu0.24.04.1 >"$apt_record/install-plan.txt"
check_dpkg_clean() {
    local audit
    audit=$(dpkg --audit) || return 1
    [ -z "$audit" ] || { printf '%s\n' "$audit" >&2; return 1; }
}
check_dpkg_clean
apt-get "${apt_opts[@]}" install -y --no-install-recommends --snapshot "$apt_snapshot" \
    containerd=2.2.1-0ubuntu1~24.04.4 \
    curl=8.5.0-2ubuntu10.16 \
    ca-certificates=20261130ubuntu0.24.04.1
check_dpkg_clean
test "$(dpkg-query -W -f='${Version}' containerd)" = '2.2.1-0ubuntu1~24.04.4'
test "$(dpkg-query -W -f='${Version}' curl)" = '8.5.0-2ubuntu10.16'
test "$(dpkg-query -W -f='${Version}' ca-certificates)" = '20261130ubuntu0.24.04.1'
dpkg-query -W -f='${db:Status-Status}\t${binary:Package}\t${Version}\n' |
    awk -F '\t' '$1 == "installed" { print $2 "\t" $3 }' |
    LC_ALL=C sort >"$apt_record/installed-packages.tsv"
sha256sum "$apt_record/installed-packages.tsv" >"$apt_record/installed-packages.tsv.sha256"
modprobe overlay
modprobe br_netfilter
cat >/etc/sysctl.d/90-kubernetes.conf <<'SYSCTL'
net.ipv4.ip_forward=1
net.bridge.bridge-nf-call-iptables=1
SYSCTL
sysctl --system
mkdir -p /etc/containerd
containerd config default >/etc/containerd/config.toml
sed -i 's/SystemdCgroup = false/SystemdCgroup = true/' /etc/containerd/config.toml
systemctl restart containerd
version=v1.36.1
tmp=
trap 'if [ -n "$tmp" ]; then rm -f "$tmp"; fi' EXIT
for name in kubeadm kubelet kubectl; do
    tmp=$(mktemp "/usr/local/bin/.${name}.XXXXXX")
    curl -fL --retry 3 "https://dl.k8s.io/release/${version}/bin/linux/amd64/${name}" -o "$tmp"
    case "$name" in
        kubeadm) expected=f35980333a4dae753807345ae359eca03f48f9945855e6a6a6708fe8b3b24038 ;;
        kubelet) expected=7efa1780c73d9fb3a464002864e582eb2d15aa691e475eaae323093d08feae14 ;;
        kubectl) expected=629d3f410e09bf49b64ae7079f7f0bda1191efed311f7d37fdbab0ad5b0ec2b7 ;;
    esac
    printf '%s  %s\n' "$expected" "$tmp" | sha256sum -c -
    chmod 755 "$tmp"
    mv -f "$tmp" "/usr/local/bin/$name"
    tmp=
done
trap - EXIT
cat >/etc/systemd/system/kubelet.service <<'UNIT'
[Unit]
Description=Kubernetes Kubelet
Wants=network-online.target
After=network-online.target containerd.service
[Service]
ExecStart=/usr/local/bin/kubelet --bootstrap-kubeconfig=/etc/kubernetes/bootstrap-kubelet.conf --kubeconfig=/etc/kubernetes/kubelet.conf --config=/var/lib/kubelet/config.yaml $KUBELET_KUBEADM_ARGS --node-ip=172.30.55.1
EnvironmentFile=-/var/lib/kubelet/kubeadm-flags.env
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
UNIT
sed -i "s/--node-ip=172.30.55.1/--node-ip=${node_ip}/" /etc/systemd/system/kubelet.service
systemctl daemon-reload
if [ "$role" = worker ]; then
    systemctl enable kubelet
    printf 'LINUX_WORKER_PREREQUISITES_COMPLETE\n'
    exit 0
fi
systemctl enable --now kubelet
kubeadm init --kubernetes-version=v1.36.1 --apiserver-advertise-address="$node_ip" --pod-network-cidr="$pod_cidr" --cri-socket=unix:///run/containerd/containerd.sock
# Credentials stay inside the private guest; do not print join tokens to serial.
install -d -m 700 /root/.kube
install -m 600 /etc/kubernetes/admin.conf /root/.kube/config
kubectl --kubeconfig=/etc/kubernetes/admin.conf get nodes -o wide
printf 'LINUX_CONTROL_PLANE_INIT_COMPLETE\n'
