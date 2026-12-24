#!/bin/sh
# Disposable Linux worker in the native-control-plane lab only.
set -eu
test "$(id -u)" = 0
test "$(hostname)" = linux-native-worker
test -f /etc/5bsd-cloud-disposable
test -f /etc/kubernetes/kubelet.conf
test ! -e /opt/cni/bin
test ! -L /opt/cni/bin
test -z "$(find /etc/cni/net.d -mindepth 1 -maxdepth 1 -print)"
export DEBIAN_FRONTEND=noninteractive
apt-get install -y containernetworking-plugins=1.1.1+ds1-3ubuntu0.24.04.3
for plugin in bridge host-local loopback portmap; do
    test -x "/usr/lib/cni/$plugin"
    sha256sum "/usr/lib/cni/$plugin"
done
dpkg-query -W -f='${Package} ${Version}\n' containernetworking-plugins
install -d -m 755 /opt/cni /etc/kubernetes/manifests
ln -s /usr/lib/cni /opt/cni/bin
umask 022
cat > /etc/cni/net.d/10-native-lab.conflist <<'EOF'
{
  "cniVersion": "0.4.0",
  "name": "native-control-lab",
  "plugins": [
    {
      "type": "bridge", "bridge": "cni-native", "isGateway": true,
      "ipMasq": true, "hairpinMode": true,
      "ipam": {
        "type": "host-local",
        "ranges": [[{"subnet": "10.245.0.0/24"}]],
        "routes": [{"dst": "0.0.0.0/0"}]
      }
    },
    {"type": "portmap", "capabilities": {"portMappings": true}}
  ]
}
EOF
sha256sum /etc/cni/net.d/10-native-lab.conflist
printf 'LINUX_NATIVE_CNI_CONFIGURED\n'
