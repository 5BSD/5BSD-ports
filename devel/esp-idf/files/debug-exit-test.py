"""Exercise the SDK's asynchronous debugger exit handling without hardware."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import types


def module(name, **values):
    result = types.ModuleType(name)
    result.__dict__.update(values)
    sys.modules[name] = result
    return result


class FatalError(Exception):
    def __init__(self, message, context=None):
        super().__init__(message)


module('click', INT=int)
module('rich_click', INT=int, Context=object)
module('click.core', Context=object)
module('esp_coredump', CoreDump=object)
module('idf_py_actions', __path__=[])
module('idf_py_actions.errors', FatalError=FatalError)
module('idf_py_actions.serial_ext', BAUD_RATE={}, PORT={})
module('idf_py_actions.tools', PropertyDict=dict,
       ensure_build_directory=lambda *args: None, generate_hints=lambda *args: [],
       get_default_serial_port=lambda *args: None,
       get_sdkconfig_value=lambda *args: None, yellow_print=lambda *args: None)

spec = importlib.util.spec_from_file_location('debug_ext_under_test', sys.argv[1])
debug = importlib.util.module_from_spec(spec)
spec.loader.exec_module(debug)

with tempfile.TemporaryDirectory(prefix='esp-debug-test-') as temp:
    root = Path(temp)
    fake = root / 'openocd'
    fake.write_text('#!/bin/sh\nexit "$1"\n')
    fake.chmod(0o755)
    (root / 'project_description.json').write_text(json.dumps({'build_dir': temp}))
    os.environ['OPENOCD_SCRIPTS'] = temp
    os.environ['PATH'] = temp + os.pathsep + os.environ.get('PATH', '')
    args = types.SimpleNamespace(build_dir=temp)
    ctx = types.SimpleNamespace(info_name='post_debug')
    for status in (0, 7):
        actions = debug.action_extensions({}, temp)['actions']
        actions['openocd']['callback']('openocd', ctx, args, None, str(status))
        try:
            actions['post_debug']['callback']('post_debug', ctx, args, block=1)
        except FatalError:
            assert status == 7, 'successful OpenOCD was reported as failed'
        else:
            assert status == 0, 'OpenOCD failure was reported as success'
print('debugger exit status is propagated')
