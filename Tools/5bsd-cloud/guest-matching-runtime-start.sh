#!/bin/sh
# Disposable matching-base lab only. Inspect partial state before any retry.
set -eu
PATH=/sbin:/bin:/usr/sbin:/usr/bin:/usr/local/sbin:/usr/local/bin
export PATH
# A caller may select a digest-pinned image already qualified for its guest.
# Configuration preview performs no guest checks or mutations.
pause_image="quay.io/dougrabson/pause@sha256:cc02d4cafcd813d02fb4137d83a9fbde86830d684329be422e3ce1df2ab1d583"
print_config=no
while [ "$#" -gt 0 ]; do
    case "$1" in
    --pause-image)
        [ "$#" -ge 2 ] || { echo "--pause-image requires a reference" >&2; exit 2; }
        pause_image=$2
        shift 2
        ;;
    --print-config) print_config=yes; shift ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done
# Restrict interpolation to an unambiguous reference, excluding TOML escapes.
case "$pause_image" in
*[!a-z0-9._:/@-]*) echo "invalid character in pause image" >&2; exit 2 ;;
esac
if ! printf '%s\n' "$pause_image" | LC_ALL=C grep -Eq '^[a-z0-9][a-z0-9._:/-]*@sha256:[0-9a-f]{64}$'; then
    echo "pause image must be a digest-pinned reference" >&2
    exit 2
fi
print_runtime_config() {
    cat <<EOF
[crio]
root = "/var/db/containers/storage"
runroot = "/var/run/containers/storage"
storage_driver = "vfs"
[crio.runtime]
default_runtime = "ocijail"
conmon = "/usr/local/bin/conmon"
[crio.runtime.runtimes.ocijail]
runtime_path = "/usr/local/bin/ocijail"
runtime_root = "/var/run/ocijail"
[crio.image]
pause_image = "${pause_image}"
[crio.network]
network_dir = "/usr/local/etc/cni/net.d"
plugin_dirs = ["/usr/local/libexec/cni"]
EOF
}
if [ "$print_config" = yes ]; then
    print_runtime_config
    exit 0
fi
test -f /tests/5bsd-cloud-disposable
test "$(sysctl -n kern.mac_capability_isolation.enforce)" = 1
test ! -e /usr/local/etc/crio/crio.conf
test ! -e /var/run/crio.pid
test ! -S /var/run/crio/crio.sock
conmon --version
ocijail --version
crio --version
kubelet --version
kubeadm version -o short
kube-proxy --version
crictl --version
mkdir -p /usr/local/etc/crio /usr/local/etc/cni/net.d
# This disposable image uses UFS; retain the packaged ZFS default for review.
test ! -e /usr/local/etc/containers/storage.conf.matching-base-original
cp -p /usr/local/etc/containers/storage.conf /usr/local/etc/containers/storage.conf.matching-base-original
cat > /usr/local/etc/containers/storage.conf <<'EOF'
[storage]
driver = "vfs"
graphroot = "/var/db/containers/storage"
runroot = "/var/run/containers/storage"
EOF
print_runtime_config > /usr/local/etc/crio/crio.conf
# The shipped containers-common policy and registry settings remain in force.
service crio onestart
service crio onestatus
sysctl kern.mac_capability_isolation.enforce
