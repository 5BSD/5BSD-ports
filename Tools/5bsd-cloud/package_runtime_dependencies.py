"""Check package metadata against explicit versioned ports RUN_DEPENDS.

This is a metadata gate, not proof that payloads or installed dependencies work.
"""
import re
import subprocess


def check_runtime_dependencies(declarations, manifest):
    declared = manifest.get('deps', {})
    checks = []
    for declaration in declarations.split():
        pattern, origin, *target = declaration.split(':')
        match = re.fullmatch(r'([A-Za-z0-9_+.-]+)(>=|<=|>|<|=)([^\s:]+)', pattern)
        if not match:
            raise ValueError('runtime dependency needs an explicit supported identity check: '+declaration)
        name, operator, minimum = match.groups()
        record = declared.get(name)
        if not record:
            raise ValueError('package omitted RUN_DEPENDS entry: '+name)
        if record.get('origin') != origin:
            raise ValueError('runtime dependency origin mismatch: '+name)
        version = record.get('version')
        if not isinstance(version,str) or not version:
            raise ValueError('runtime dependency version missing: '+name)
        comparison = subprocess.check_output(['/usr/local/sbin/pkg-static','version','-t',version,minimum],text=True).strip()
        allowed = {'>=':('>','='),'<=':('<','='),'>':('>',),'<':('<',),'=':('=',)}[operator]
        if comparison not in allowed:
            raise ValueError('runtime dependency version violates '+pattern+': '+version)
        checks.append({'name':name,'origin':origin,'constraint':operator+minimum,'version':version})
    return checks
