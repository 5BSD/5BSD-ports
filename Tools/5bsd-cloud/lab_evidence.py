"""Validate flat, explicitly requested lab evidence before writing any files."""
import tarfile


def read_evidence_archive(path, expected, *, allow_missing=False):
    """Read validated members; partial mode is for failure diagnostics only.

    Callers accepting missing files must report them and cannot infer success
    from this function returning. All member/path/type checks still apply.
    """
    expected = tuple(expected)
    if not expected or len(set(expected)) != len(expected):
        raise ValueError("empty or duplicate evidence names")
    if any(not name or name in (".", "..") or "/" in name for name in expected):
        raise ValueError("evidence names must be flat filenames")
    files = {}
    with tarfile.open(path, mode="r:") as archive:
        for member in archive:
            if member.name not in expected or member.name in files or not member.isfile():
                raise ValueError("unexpected, duplicate or non-regular evidence: " + member.name)
            with archive.extractfile(member) as stream:
                data = stream.read()
            if len(data) != member.size:
                raise ValueError("truncated evidence: " + member.name)
            files[member.name] = data
    if not allow_missing and set(files) != set(expected):
        raise ValueError("missing evidence: " + ", ".join(sorted(set(expected) - set(files))))
    return files


def storage_workers(processes):
    """Find observed containers/storage archive workers in headerless ps output.

    This is a point-in-time worker inventory, not proof all runtime work ended.
    """
    workers = []
    seen = set()
    for line in processes.splitlines():
        fields = line.split(None, 2)
        if len(fields) != 3 or not all(value.isdecimal() for value in fields[:2]):
            raise ValueError("malformed process inventory")
        pid, parent = map(int, fields[:2])
        if pid in seen:
            raise ValueError("invalid or duplicate process ID")
        seen.add(pid)
        command = fields[2]
        if command.split()[0].rsplit('/', 1)[-1] in ('storage-untar', 'storage-applyLayer', 'storage-tar'):
            workers.append({'pid': pid, 'parent_pid': parent, 'command': command})
    if not seen:
        raise ValueError("empty process inventory")
    return sorted(workers, key=lambda worker: worker['pid'])
