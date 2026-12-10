#!/bin/bash
# Disposable Linux guest only. Never run on the host.
set -euxo pipefail
[ -f /etc/5bsd-cloud-disposable ]
[ "$(uname -s)" = Linux ] && [ "$(id -u)" = 0 ]
role=${1:-control-plane}
case "$role" in
 control-plane) node_ip=172.30.55.1 ;;
 worker) node_ip=172.30.56.2 ;;
 *) exit 64 ;;
esac
node_ip=${2:-$node_ip}
pod_cidr=${3:-10.244.0.0/16}
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y containerd curl ca-certificates
# Lab fixture: background apt work steals CPU from etcd on a TCG guest.
systemctl mask --now unattended-upgrades.service apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service || true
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
/usr/local/sbin/configure-5bsd-tcg-containerd
systemctl restart containerd
version=v1.36.1
for name in kubeadm kubelet kubectl; do
    curl -fL --retry 3 "https://dl.k8s.io/release/${version}/bin/linux/amd64/${name}" -o "/usr/local/bin/${name}"
    curl -fL --retry 3 "https://dl.k8s.io/release/${version}/bin/linux/amd64/${name}.sha256" -o "/tmp/${name}.sha256"
    printf '%s  %s\n' "$(cat /tmp/${name}.sha256)" "/usr/local/bin/${name}" | sha256sum -c -
    chmod 755 "/usr/local/bin/${name}"
done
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
