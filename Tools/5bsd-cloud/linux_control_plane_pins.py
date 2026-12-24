"""Immutable package and binary inputs for the disposable Linux lab."""

APT_SNAPSHOT = '20261203T000000Z'
APT_PACKAGES = {
    'containerd': '2.2.1-0ubuntu1~24.04.4',
    'curl': '8.5.0-2ubuntu10.16',
    'ca-certificates': '20261130ubuntu0.24.04.1',
}
APT_INRELEASE_SHA256 = {
    'noble': 'cdb2f31d809f589719a53c6ad15f255b27569c4059542ada282aaa21b8e164b0',
    'noble-updates': '4aa2de1b3e7d0a78aa11c325374bc6b8c9451ec195c13be2dfa2704f7cddc680',
    'noble-security': '616e20f7c309fb789c42d0fbd3c54bb981092415912b0b9cf03a58eb94af0deb',
}
APT_MAIN_AMD64_PACKAGES_XZ_SHA256 = {
    'noble': '2a6a199e1031a5c279cb346646d594993f35b1c03dd4a82aaa0323980dd92451',
    'noble-updates': '461f6f837e98aeea35967a62bc5128f0cb02e642d197bf2e3e79cd7e55f88c9b',
    'noble-security': 'db3c4da2964f92fb627f231e1b7b208c790a7488e3f6563a36d179e0d7383f48',
}
KUBERNETES_VERSION = 'v1.36.1'
KUBERNETES_BINARY_SHA256 = {
    'kubeadm': 'f35980333a4dae753807345ae359eca03f48f9945855e6a6a6708fe8b3b24038',
    'kubelet': '7efa1780c73d9fb3a464002864e582eb2d15aa691e475eaae323093d08feae14',
    'kubectl': '629d3f410e09bf49b64ae7079f7f0bda1191efed311f7d37fdbab0ad5b0ec2b7',
}
