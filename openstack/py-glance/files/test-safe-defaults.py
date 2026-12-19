#!/usr/bin/env python3
"""Check staged Glance auth selection and config file placement."""
import ast
import configparser
from pathlib import Path
import sys
import tempfile

from oslo_config import cfg

prefix = Path(sys.argv[1])
site = Path(sys.argv[2])
etc = prefix / 'etc/glance'
config = configparser.ConfigParser(interpolation=None, strict=False)
config.read(etc / 'glance-api.conf.sample')
assert config.get('paste_deploy', 'flavor') == 'keystone'
paste = configparser.ConfigParser(interpolation=None, strict=False)
paste.read(etc / 'glance-api-paste.ini.sample')
pipeline = paste.get('composite:api', 'keystone').split()
assert 'authtoken' in pipeline and 'context' in pipeline
assert pipeline.index('authtoken') < pipeline.index('context')
assert 'unauthenticated-context' not in pipeline
assert paste.get('filter:authtoken', 'paste.filter_factory') == 'keystonemiddleware.auth_token:filter_factory'
assert paste.get('app:healthcheck', 'disable_by_file_path') == str(Path(sys.argv[3]) / 'etc/glance/healthcheck_disable')
source = ast.parse((site / 'glance/common/config.py').read_text())
flavors = [node for node in ast.walk(source) if isinstance(node, ast.Call)
           and node.args and isinstance(node.args[0], ast.Constant)
           and node.args[0].value == 'flavor'
           and isinstance(node.func, ast.Attribute) and node.func.attr == 'StrOpt']
assert len(flavors) == 1
assert any(kw.arg == 'default' and isinstance(kw.value, ast.Constant)
           and kw.value.value == 'keystone' for kw in flavors[0].keywords)
# Execute the actual staged option and selector with the real oslo.config
# parser, without importing or pretending to run the Glance service.
option = eval(compile(ast.Expression(flavors[0]), '<glance flavor option>', 'eval'),
              {'cfg': cfg, '_': lambda text: text})
selector = next(node for node in source.body
                if isinstance(node, ast.FunctionDef) and node.name == '_get_deployment_flavor')

def select(config_path=None):
    conf = cfg.ConfigOpts()
    conf.register_opt(option, group='paste_deploy')
    conf(args=[], default_config_files=[str(config_path)] if config_path else [])
    namespace = {'CONF': conf}
    exec(compile(ast.Module(body=[selector], type_ignores=[]), '<glance selector>', 'exec'), namespace)
    return namespace['_get_deployment_flavor']()

assert select() == '-keystone'  # omitted config file and omitted option
assert select(etc / 'glance-api.conf.sample') == '-keystone'
with tempfile.TemporaryDirectory(prefix='glance-config-') as directory:
    config_file = Path(directory) / 'glance.conf'
    config_file.write_text('[paste_deploy]\nflavor = keystone+caching\n')
    assert select(config_file) == '-keystone+caching'

samples = [p for p in etc.rglob('*') if p.is_file()]
assert len(samples) == 37 and all(p.name.endswith('.sample') for p in samples)
print('PASS: oslo.config default and configured flavors, Keystone pipeline, and 37 configuration samples')
