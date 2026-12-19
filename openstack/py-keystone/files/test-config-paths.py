#!/usr/bin/env python3
"""Check the staged Keystone's prefixed paths and SSO sample."""
import ast
from pathlib import Path
import sys
import tempfile

from oslo_config import cfg

stage = Path(sys.argv[1])
site = Path(sys.argv[2])
config_root = str(Path(sys.argv[3]) / 'etc/keystone')
expected = {
    'jwt_tokens.py': {'/jws-keys/public', '/jws-keys/private'},
    'federation.py': {'/sso_callback_template.html'},
    'fernet_receipts.py': {'/fernet-keys/'},
    'identity.py': {'/domains'},
    'fernet_tokens.py': {'/fernet-keys/'},
    'saml.py': {'/saml2_idp_metadata.xml'},
    'credential.py': {'/credential-keys/'},
    'constants.py': {'/ssl/certs/signing_cert.pem', '/ssl/private/signing_key.pem'},
}
for name, suffixes in expected.items():
    source = ast.parse((site / 'keystone/conf' / name).read_text())
    strings = {node.value for node in ast.walk(source)
               if isinstance(node, ast.Constant) and isinstance(node.value, str)}
    assert all(config_root + suffix in strings for suffix in suffixes), name
    assert not any(value.startswith('/etc/keystone/') for value in strings), name
# Parse absent and explicitly configured paths using oslo.config and the
# staged source's actual option declarations, omitting only help text.
selected = {
    'fernet_tokens.py': ('fernet_tokens', 'key_repository', '/fernet-keys/'),
    'credential.py': ('credential', 'key_repository', '/credential-keys/'),
    'identity.py': ('identity', 'domain_config_dir', '/domains'),
    'federation.py': ('federation', 'sso_callback_template', '/sso_callback_template.html'),
}

def load_options():
    conf = cfg.ConfigOpts()
    for filename, (group, key, _) in selected.items():
        source = ast.parse((site / 'keystone/conf' / filename).read_text())
        options = [node for node in ast.walk(source) if isinstance(node, ast.Call)
                   and isinstance(node.func, ast.Attribute) and node.func.attr == 'StrOpt'
                   and node.args and isinstance(node.args[0], ast.Constant)
                   and node.args[0].value == key]
        assert len(options) == 1, (filename, key)
        option = options[0]
        option.keywords = [keyword for keyword in option.keywords if keyword.arg != 'help']
        opt = eval(compile(ast.Expression(option), filename, 'eval'), {'cfg': cfg})
        conf.register_opt(opt, group=group)
    return conf

conf = load_options()
conf(args=[])
for group, key, suffix in selected.values():
    assert getattr(conf[group], key) == config_root + suffix
with tempfile.TemporaryDirectory(prefix='keystone-config-') as directory:
    config_file = Path(directory) / 'keystone.conf'
    config_file.write_text(''.join(f'[{group}]\n{key} = /custom/{group}\n'
                                   for group, key, _ in selected.values()))
    conf = load_options()
    conf(args=[], default_config_files=[str(config_file)])
    for group, key, _ in selected.values():
        assert getattr(conf[group], key) == '/custom/' + group

sample = stage / 'etc/keystone/sso_callback_template.html.sample'
assert sample.is_file()
assert not sample.with_suffix('').exists()
print('PASS: prefixed Keystone defaults, explicit overrides, and SSO sample')
