#!/bin/bash
# Disposable Linux guest only. Never run on the host.
set -euxo pipefail
[ -f /etc/5bsd-cloud-disposable ]
[ "$(uname -s)" = Linux ] && [ "$(id -u)" = 0 ]

# BEGIN recover_runtime
# A control-plane reboot or host-load stall can leave containerd with dead shim state for the static pods;
# the kubelet then loops on KillPodSandbox (DeadlineExceeded) and never starts a new etcd/kube-apiserver.
# Stop the kubelet, remove every stale container and task from containerd's k8s.io namespace, restart
# containerd and start the kubelet again. etcd data (/var/lib/etcd) is not touched.
recover_runtime() {
    systemctl stop kubelet
    for id in $(ctr -n k8s.io tasks ls | awk 'NR>1 {print $1}'); do
        timeout 60 ctr -n k8s.io tasks delete -f "$id" >/dev/null 2>&1 || true
    done
    for id in $(ctr -n k8s.io containers ls -q); do
        timeout 60 ctr -n k8s.io containers delete "$id" >/dev/null 2>&1 || true
    done
    systemctl restart containerd
    systemctl start kubelet
}
# END recover_runtime

# Lab fixups for a control plane (idempotent; also runnable on a live one: `bootstrap-control-plane fixups`).
lab_fixups() {
    export KUBECONFIG=/etc/kubernetes/admin.conf
    # Background apt work steals CPU from etcd on a TCG guest.
    systemctl mask --now unattended-upgrades.service apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service || true
    # Slow-TCG leader-election timing (same values as guest-linux-leader-timing.py):
    # the defaults (15s/10s/2s) lose the lease whenever the API server answers slowly.
    for component in kube-controller-manager kube-scheduler; do
        manifest=/etc/kubernetes/manifests/$component.yaml
        if ! grep -q -- '--leader-elect-renew-deadline' "$manifest"; then
            sed -i 's#^\( *\)- --leader-elect=true$#\1- --leader-elect=true\n\1- --leader-elect-lease-duration=60s\n\1- --leader-elect-renew-deadline=40s\n\1- --leader-elect-retry-period=5s#' "$manifest"
        fi
    done
    # Linux CNI for the control-plane node: standard bridge + host-local on the node's own PodCIDR.
    apt-get install -y containernetworking-plugins
    install -d /opt/cni/bin /etc/cni/net.d
    for plugin in /usr/lib/cni/*; do ln -sfn "$plugin" "/opt/cni/bin/$(basename "$plugin")"; done
    kubectl wait --request-timeout=300s --timeout=300s --for='jsonpath={.spec.podCIDR}' nodes -l node-role.kubernetes.io/control-plane
    cidr=$(kubectl get nodes -l node-role.kubernetes.io/control-plane -o jsonpath='{.items[0].spec.podCIDR}')
    gateway=${cidr%/*}; gateway=${gateway%.*}.1
    cat >/etc/cni/net.d/10-5bsd-cp-bridge.conflist <<CONF
{"cniVersion":"1.0.0","name":"5bsd-cp","plugins":[
 {"type":"bridge","bridge":"cni-cp","isGateway":true,"ipMasq":true,"hairpinMode":true,
  "ipam":{"type":"host-local","ranges":[[{"subnet":"$cidr","gateway":"$gateway"}]],"routes":[{"dst":"0.0.0.0/0"}]}},
 {"type":"portmap","capabilities":{"portMappings":true}}]}
CONF
    # Routes to the worker PodCIDRs live in /etc/5bsd/pod-routes ("<cidr> via <worker ip>", written by
    # join-worker.py --cp-pod-route) and are re-applied at every boot by this unit.
    install -d /etc/5bsd
    touch /etc/5bsd/pod-routes
    cat >/usr/local/sbin/5bsd-pod-routes <<'ROUTES'
#!/bin/sh
while read -r cidr via gateway; do
    [ "$via" = via ] && ip route replace "$cidr" via "$gateway"
done </etc/5bsd/pod-routes
ROUTES
    chmod 755 /usr/local/sbin/5bsd-pod-routes
    cat >/etc/systemd/system/5bsd-pod-routes.service <<'UNIT'
[Unit]
Description=Routes to 5BSD worker pod networks
After=network-online.target
Wants=network-online.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/5bsd-pod-routes
[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload
    systemctl enable --now 5bsd-pod-routes.service
}
role=${1:-control-plane}
if [ "$role" = recover-runtime ]; then recover_runtime; printf 'LINUX_CONTROL_PLANE_RUNTIME_RECOVERED\n'; exit 0; fi
if [ "$role" = fixups ]; then lab_fixups; printf 'LINUX_CONTROL_PLANE_FIXUPS_COMPLETE\n'; exit 0; fi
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
cat >/root/kubeadm-init.yaml <<INIT
apiVersion: kubeadm.k8s.io/v1beta4
kind: InitConfiguration
localAPIEndpoint: {advertiseAddress: $node_ip}
nodeRegistration: {criSocket: unix:///run/containerd/containerd.sock}
---
apiVersion: kubeadm.k8s.io/v1beta4
kind: ClusterConfiguration
kubernetesVersion: v1.36.1
networking: {podSubnet: $pod_cidr}
controllerManager:
  extraArgs:
  - {name: leader-elect-lease-duration, value: 60s}
  - {name: leader-elect-renew-deadline, value: 40s}
  - {name: leader-elect-retry-period, value: 5s}
scheduler:
  extraArgs:
  - {name: leader-elect-lease-duration, value: 60s}
  - {name: leader-elect-renew-deadline, value: 40s}
  - {name: leader-elect-retry-period, value: 5s}
INIT
kubeadm init --config=/root/kubeadm-init.yaml
# Credentials stay inside the private guest; do not print join tokens to serial.
install -d -m 700 /root/.kube
install -m 600 /etc/kubernetes/admin.conf /root/.kube/config
kubectl --kubeconfig=/etc/kubernetes/admin.conf get nodes -o wide
lab_fixups
printf 'LINUX_CONTROL_PLANE_INIT_COMPLETE\n'
