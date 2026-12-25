#!/usr/bin/env python3
"""Exercise the staged toolchain's Pico 2 code generation and C/C++ runtimes."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
bin_dir = root / 'bin'
gcc = bin_dir / 'riscv32-pico-elf-gcc'
gxx = bin_dir / 'riscv32-pico-elf-g++'
readelf = bin_dir / 'riscv32-pico-elf-readelf'
nm = bin_dir / 'riscv32-pico-elf-nm'
gdb = bin_dir / 'riscv32-pico-elf-gdb'
architectures = (
    ('hazard3-rp2350', '-mcpu=hazard3-rp2350'),
    ('preferred ISA', '-march=rv32ima_zicsr_zifencei_zba_zbb_zbs_zbkb_zca_zcb_zcmp'),
    ('fallback ISA', '-march=rv32imac_zicsr_zifencei_zba_zbb_zbs_zbkb'),
    ('Hazard3 simulator ISA', '-march=rv32ima_zicsr_zifencei_zilsd_zba_zbb_zbs_zbkb_zbkx_zca_zcb_zclsd_zcmp_zibi'),
)

def run(args):
    return subprocess.run([str(x) for x in args], check=True, text=True,
                          stdout=subprocess.PIPE).stdout

if run([gcc, '-dumpmachine']).strip() != 'riscv32-pico-elf':
    raise RuntimeError('compiler target is not riscv32-pico-elf')
sysroot = Path(run([gcc, '-print-sysroot']).strip()).resolve()
if not sysroot.is_relative_to(root.resolve()) or not sysroot.is_dir():
    raise RuntimeError('compiler sysroot is outside the staged toolchain')
try:
    gdb_output = run([gdb, '-nx', '-batch',
                      '-ex', 'python import gdb; print("PICO_GDB_MODULE=" + gdb.__file__)'])
except subprocess.CalledProcessError as exc:
    raise RuntimeError('GDB Python support did not run') from exc
module_line = next((line for line in gdb_output.splitlines()
                    if line.startswith('PICO_GDB_MODULE=')), None)
expected_module = (root / 'share' / 'gdb' / 'python' / 'gdb' / '__init__.py').resolve()
if module_line is None or Path(module_line.split('=', 1)[1]).resolve() != expected_module:
    raise RuntimeError('GDB did not load Python support from the staged toolchain')
with tempfile.TemporaryDirectory(prefix='pico-riscv-port-test-') as temp:
    directory = Path(temp)
    c = directory / 'smoke.c'
    cpp = directory / 'smoke.cc'
    nano_c = directory / 'nano.c'
    c.write_text('#include <stdlib.h>\nint main(void) { void *p = malloc(8); free(p); return 0; }\n')
    cpp.write_text('#include <vector>\nint main() { std::vector<int> v(2, 7); return v[0] != 7; }\n')
    nano_c.write_text('#include <string.h>\nvolatile char out[8]; int main(void) { memcpy((void *)out, "Pico", 5); return out[0] != 80; }\n')
    paths = []
    for index, (arch, arch_flag) in enumerate(architectures):
        flags = [arch_flag, '-mabi=ilp32', '-mstrict-align', '-mtune=hazard3']
        libc = Path(run([gcc, *flags, '-print-file-name=libc.a']).strip())
        nano = Path(run([gcc, *flags, '-print-file-name=libc_nano.a']).strip())
        libstdcxx = Path(run([gxx, *flags, '-print-file-name=libstdc++.a']).strip())
        if not libc.is_file() or not nano.is_file() or not libstdcxx.is_file():
            raise RuntimeError(f'{arch}: target runtime archives are missing')
        if any(not archive.resolve().is_relative_to(root.resolve())
               for archive in (libc, nano, libstdcxx)):
            raise RuntimeError(f'{arch}: target runtime archive is outside the staged toolchain')
        paths.append(libc.resolve())
        nano_elf = directory / f'nano-{index}.elf'
        run([gcc, *flags, '-fno-builtin', '-nostdlib', '-nostartfiles', '-Wl,-e,main',
             nano_c, '-lc_nano', '-o', nano_elf])
        if not re.search(r'\bT memcpy$', run([nm, nano_elf]), re.MULTILINE):
            raise RuntimeError(f'{arch}: Newlib Nano memcpy was not linked')
        for compiler, source, label in ((gcc, c, 'c'), (gxx, cpp, 'cxx')):
            obj = directory / f'{label}-{index}.o'
            elf = directory / f'{label}-{index}.elf'
            run([compiler, *flags, '-c', source, '-o', obj])
            attrs = run([readelf, '-A', obj])
            match = re.search(r'Tag_RISCV_arch: "([^"]+)"', attrs)
            if not match or not match.group(1).startswith('rv32'):
                raise RuntimeError(f'{arch}: missing RISC-V architecture attributes')
            if re.search(r'(?:^|_)[fdq][0-9]', match.group(1)):
                raise RuntimeError(f'{arch}: unexpected floating-point ISA attribute')
            run([compiler, *flags, '-specs=nosys.specs', source, '-o', elf])
            if not elf.is_file():
                raise RuntimeError(f'{arch}: {label} link did not produce an ELF')
            if index == 0 and label == 'cxx':
                gdb_files = run([gdb, '-nx', '-batch', '-ex', f'file {elf}',
                                 '-ex', 'info files'])
                if 'file type elf32-littleriscv' not in gdb_files:
                    raise RuntimeError('GDB could not identify the RISC-V ELF')
        print(f'{arch}: C and C++ compile/link passed with {libc}', flush=True)
    if paths[0] != paths[1]:
        raise RuntimeError('hazard3-rp2350 did not select the preferred libc multilib')
    if paths[1] == paths[2]:
        raise RuntimeError('preferred and fallback architectures selected the same libc multilib')
    if paths[3] in paths[1:3]:
        raise RuntimeError('Hazard3 simulator selected a hardware libc multilib')
print('PICO_RISCV_TOOLCHAIN_TEST_PASS')
