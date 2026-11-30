#!/usr/bin/env python3.12
"""Check pre-join service policy for the disposable native worker image."""
import shlex
from pathlib import Path

from worker_boot_config import prejoin_rc_conf


TOOLS = Path(__file__).parent
builder = (TOOLS / 'build-worker.py').read_text()
values = dict(item.split('=', 1) for item in shlex.split(prejoin_rc_conf()))
assert values == {'crio_enable': 'YES', 'kubelet_enable': 'NO'}, values
assert 'write_text(prejoin_rc_conf())' in builder
print('PASS: CRI-O starts in the pre-join image; kubelet waits for kubeadm config')
