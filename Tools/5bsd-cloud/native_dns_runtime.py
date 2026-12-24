"""Fail-closed CRI identity and on-disk CoreDNS measurement for lab probes.

CRI status is runtime-reported evidence; file hashes do not measure loaded pages.
"""
import hashlib, os, re, stat
from pathlib import Path


def require(condition, message):
    if not condition: raise RuntimeError(message)


def hash_container_binary(root):
    require(hasattr(os,'O_NOFOLLOW') and hasattr(os,'O_DIRECTORY'),'safe open flags unavailable')
    require(isinstance(root,str) and os.path.isabs(root) and root!='/' and os.path.realpath(root)==root,'runtime root not canonical')
    flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
    fd=os.open('/',flags)
    try:
        for part in Path(root).parts[1:]+('usr','local','bin'):
            nxt=os.open(part,flags,dir_fd=fd);os.close(fd);fd=nxt
        filefd=os.open('coredns',os.O_RDONLY|os.O_NOFOLLOW,dir_fd=fd)
        try:
            before=os.fstat(filefd);require(stat.S_ISREG(before.st_mode),'CoreDNS executable is not regular')
            h=hashlib.sha256()
            while True:
                block=os.read(filefd,1048576)
                if not block:break
                h.update(block)
            after=os.fstat(filefd)
            require((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns,before.st_ctime_ns)==(after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns,after.st_ctime_ns),'CoreDNS file changed during measurement')
            return h.hexdigest()
        finally:os.close(filefd)
    finally:os.close(fd)


def inspect_runtime(run, cri, inventory, uid, ip, image_id, expected_binary_sha, measure=hash_container_binary):
    require(re.fullmatch(r'[0-9a-f]{64}',expected_binary_sha) is not None,'binary SHA-256 required')
    def read(args):
        import json
        return json.loads(run(cri+args))
    ids=inventory.sandbox_ids(read(['pods','-o','json']),uid)
    require(len(ids)==1,'expected exactly one owned sandbox')
    sid=ids[0];first=read(['inspectp','-o','json',sid])
    sandbox=inventory.sandbox_evidence(first,uid,ip,'')
    require(sandbox['sandbox_id']==sid,'sandbox ID mismatch')
    listing=read(['ps','-a','--pod',sid,'-o','json'])
    require(isinstance(listing,dict) and isinstance(listing.get('containers'),list),'invalid container list')
    candidates=[]
    for item in listing['containers']:
        require(isinstance(item,dict) and isinstance(item.get('id'),str) and item['id'],'invalid container ID')
        detail=read(['inspect','-o','json',item['id']])
        if ((detail.get('status') or {}).get('metadata') or {}).get('name')=='coredns':candidates.append((item['id'],detail))
    require(len(candidates)==1,'expected exactly one CoreDNS container')
    cid,detail=candidates[0]
    observed=inventory.container_evidence(detail,cid,sid,image_id,'coredns','FreeBSD')
    require(observed.get('root_source')=='runtimeSpec','runtime root unavailable')
    digest=measure(observed['root']);require(digest==expected_binary_sha,'running container root CoreDNS hash mismatch')
    second=read(['inspect','-o','json',cid]);observed_again=inventory.container_evidence(second,cid,sid,image_id,'coredns','FreeBSD')
    require(observed_again==observed,'container identity changed during measurement')
    require(inventory.sandbox_evidence(read(['inspectp','-o','json',sid]),uid,ip,'')==sandbox,'sandbox identity changed during measurement')
    require(inventory.sandbox_ids(read(['pods','-o','json']),uid)==[sid],'sandbox inventory changed during measurement')
    return {'sandbox':sandbox,'container':observed,'binary_sha256':digest,
        'handler_scope':'CRI-O configured default with empty requested handler; actual runtime binary not measured',
        'binary_scope':'current root filesystem bytes; loaded executable pages not measured'}
