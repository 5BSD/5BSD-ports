"""Configuration for an unjoined native Kubernetes worker image."""
import ipaddress
import re


def prejoin_rc_conf(hostname, cluster_ip=None):
    """Start SSH, time service and CRI-O; defer kubelet until join."""
    if not isinstance(hostname, str) or not re.fullmatch(
            r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', hostname):
        raise ValueError('worker hostname must be a DNS label')
    cluster = ''
    if cluster_ip is not None:
        try:
            address = ipaddress.IPv4Address(cluster_ip)
        except ipaddress.AddressValueError as error:
            raise ValueError('cluster IP must be a worker address in 172.30.55.0/24 or 172.30.56.0/24') from error
        networks = (ipaddress.IPv4Network('172.30.55.0/24'),
                    ipaddress.IPv4Network('172.30.56.0/24'))
        network = next((candidate for candidate in networks if address in candidate), None)
        if network is None or address in (network.network_address, network.broadcast_address,
                                          network.network_address + 1):
            raise ValueError('cluster IP must be an available worker address in 172.30.55.0/24 or 172.30.56.0/24')
        # Keep QEMU's unique NIC MAC and install the cluster address as an
        # alias. Combining ether and inet in one ifconfig setting did not
        # reliably restore this interface after reboot in earlier lab runs.
        cluster = ('ifconfig_vtnet1="up"\n'
                   f'ifconfig_vtnet1_alias0="inet {address}/24"\n')
    return (f'hostname="{hostname}"\nifconfig_vtnet0="DHCP"\n' + cluster +
            'sshd_enable="YES"\nntpd_enable="YES"\ncrio_enable="YES"\nkubelet_enable="NO"\n')


def prejoin_sysctl_conf(existing, enable_ipv4_forwarding=False):
    """Configure Linux ELF support and Kubernetes bridge filtering."""
    if not isinstance(existing, str):
        raise ValueError('existing sysctl.conf must be text')
    lines = [line for line in existing.splitlines()
             if not re.match(r'^\s*(?:kern\.elf64\.fallback_brand|net\.link\.bridge\.pfil_member)\s*=', line)]
    if enable_ipv4_forwarding:
        lines = [line for line in lines
                 if not re.match(r'^\s*net\.inet\.ip\.forwarding\s*=', line)]
    lines.append('kern.elf64.fallback_brand=3')
    lines.append('net.link.bridge.pfil_member=1')
    if enable_ipv4_forwarding:
        lines.append('net.inet.ip.forwarding=1')
    return '\n'.join(lines) + '\n'


DEFAULT_PAUSE_IMAGE = ('quay.io/dougrabson/pause@sha256:'
                       'cc02d4cafcd813d02fb4137d83a9fbde86830d684329be422e3ce1df2ab1d583')


def parse_pause_image(value):
    """Accept only a digest-pinned image reference that is safe inside TOML."""
    if not isinstance(value, str) or not re.fullmatch(
            r'[a-z0-9]+(?:[._-][a-z0-9]+)*(?::[0-9]+)?(?:/[a-z0-9]+(?:[._-][a-z0-9]+)*)+'
            r'@sha256:[0-9a-f]{64}', value):
        raise ValueError('pause image must be registry/name@sha256:<64 hex>')
    return value
