"""Configuration for an unjoined native Kubernetes worker image."""


def prejoin_rc_conf():
    """Start CRI-O for qualification, but defer kubelet until kubeadm join."""
    return 'crio_enable="YES"\nkubelet_enable="NO"\n'
