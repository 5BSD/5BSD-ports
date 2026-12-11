#!/usr/bin/env python3.12
"""Apply the lab control-plane fixups (leader-election timing, Linux CNI, pod-route unit, apt masking)
to an already bootstrapped disposable control plane by running linux-control-plane-bootstrap.sh in
`fixups` mode over its authenticated loopback SSH. A fresh bootstrap runs the same code itself."""
import argparse
from pathlib import Path
import subprocess

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('--control-plane', type=Path, required=True, help='control-plane work dir (id_ed25519, known_hosts)')
p.add_argument('--port', type=int, required=True)
p.add_argument('--work', type=Path, required=True, help='new evidence directory under /usr/obj')
a = p.parse_args()
cp, work = a.control_plane.resolve(), a.work.resolve()
if not (cp.is_relative_to('/usr/obj') and work.is_relative_to('/usr/obj')) or work.exists():
    p.error('lab directories under /usr/obj and a new work directory required')
work.mkdir(mode=0o700)
script = Path(__file__).with_name('linux-control-plane-bootstrap.sh').read_bytes()
run = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes',
                      '-o', 'UserKnownHostsFile=' + str(cp / 'known_hosts'), '-i', str(cp / 'id_ed25519'),
                      '-p', str(a.port), 'tester@127.0.0.1', 'sudo test -f /etc/5bsd-cloud-disposable && sudo bash -s fixups'],
                     input=script, capture_output=True, timeout=1800)
(work / 'fixups.log').write_bytes(run.stdout + run.stderr)
print('FIXUPS_APPLIED' if run.returncode == 0 else 'FIXUPS_FAILED', work / 'fixups.log')
raise SystemExit(run.returncode)
