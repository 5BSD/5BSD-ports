#!/usr/bin/env python3
"""Run the locally installed Pico SDK's CMake build for declared inputs."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser()
    for name in ('sdk-path', 'toolchain-bin', 'cmake', 'ninja', 'host-prefix',
                 'board', 'platform', 'triple', 'output'):
        parser.add_argument('--' + name, required=True)
    parser.add_argument('--source-file', action='append', default=[])
    parser.add_argument('--source-name', action='append', default=[])
    args = parser.parse_args()
    if len(args.source_file) != len(args.source_name):
        parser.error('source file/name counts differ')
    sdk = Path(args.sdk_path)
    compiler = Path(args.toolchain_bin) / (args.triple + '-gcc')
    if not (sdk / 'pico_sdk_init.cmake').is_file() or not compiler.is_file():
        parser.error('SDK initialization file or target compiler missing')
    output = Path(args.output).absolute()
    with tempfile.TemporaryDirectory(prefix='bazel-pico2-') as tmp:
        project = Path(tmp) / 'project'
        project.mkdir()
        for src, name in zip(args.source_file, args.source_name):
            rel = Path(name)
            if not name or rel.is_absolute() or '..' in rel.parts:
                parser.error('invalid source name')
            dest = project / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            dest.chmod(Path(src).stat().st_mode & 0o777)
        env = os.environ.copy()
        env['HOME'] = tmp
        env['PATH'] = args.toolchain_bin + ':' + str(Path(args.host_prefix) / 'bin') + ':/usr/bin:/bin'
        env['PICO_SDK_PATH'] = args.sdk_path
        subprocess.run([
            args.cmake, '-S', str(project), '-B', str(output), '-G', 'Ninja',
            '-DCMAKE_MAKE_PROGRAM=' + args.ninja,
            '-DCMAKE_PREFIX_PATH=' + args.host_prefix,
            '-DPICO_SDK_PATH=' + args.sdk_path,
            '-DPICO_BOARD=' + args.board,
            '-DPICO_PLATFORM=' + args.platform,
            '-DPICO_TOOLCHAIN_PATH=' + args.toolchain_bin,
            '-DPICO_GCC_TRIPLE=' + args.triple,
        ], env=env, check=True)
        subprocess.run([args.cmake, '--build', str(output)], env=env, check=True)


if __name__ == '__main__':
    main()
