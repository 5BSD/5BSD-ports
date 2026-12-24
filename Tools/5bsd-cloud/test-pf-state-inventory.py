#!/usr/bin/env python3.12
"""Compile and test native PF export decoding without opening /dev/pf."""
import json
from pathlib import Path
import subprocess
import tempfile

source = Path(__file__).with_name('pf-state-inventory.c').resolve()
with tempfile.TemporaryDirectory(prefix='pf-state-inventory-test-') as directory:
    root = Path(directory)
    fixture = root/'fixture.c'
    fixture.write_text('#define main collector_main\n#include '+json.dumps(str(source))+r'''
#undef main
int main(void) {
 struct pfsync_state s;
 memset(&s, 0, sizeof(s));
 s.id = htobe64(UINT64_C(0x0102030405060708));
 s.creatorid = htonl(0x12345678);
 s.creation = htonl(120); s.expire = htonl(59);
 s.proto = IPPROTO_UDP; s.direction = PF_IN; s.timeout = 7;
 memcpy(s.ifname, "vnet\"1", 6);
 s.key[PF_SK_WIRE].af = AF_INET;
 s.key[PF_SK_STACK].af = AF_INET;
 s.key[PF_SK_WIRE].port[0] = htons(41000);
 s.key[PF_SK_WIRE].port[1] = htons(5353);
 s.key[PF_SK_WIRE].rdomain = htons(3);
 inet_pton(AF_INET, "10.246.1.4", &s.key[PF_SK_WIRE].addr[0]);
 inet_pton(AF_INET, "10.103.1.2", &s.key[PF_SK_WIRE].addr[1]);
 s.key[PF_SK_STACK] = s.key[PF_SK_WIRE];
 inet_pton(AF_INET, "10.246.1.5", &s.key[PF_SK_STACK].addr[1]);
 print_state(&s);
 return 0;
}
''')
    for src, output in ((source, root/'collector'), (fixture, root/'fixture')):
        subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O2', str(src), '-o', str(output)], check=True)
    value = json.loads(subprocess.check_output([str(root/'fixture')]))
    assert value['id'] == '0102030405060708' and value['creator_id'] == '12345678'
    assert value['age_seconds'] == 120 and value['expires_in_seconds'] == 59
    assert value['timeout_class'] == 7 and value['direction'] == 'in'
    assert value['interface'] == 'vnet"1'
    assert value['wire']['ports'] == [41000, 5353] and value['wire']['rdomain'] == 3
    assert value['wire']['addresses'] == ['10.246.1.4', '10.103.1.2']
    assert value['stack']['addresses'] == ['10.246.1.4', '10.246.1.5']
    invalid = subprocess.run([str(root/'collector'), 'invalid'], capture_output=True)
    assert invalid.returncode == 2 and not invalid.stdout
print('PASS: native compile, byte-order/tuple/expiry decoding, JSON escaping, argument rejection; no PF device opened')
