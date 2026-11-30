#!/usr/bin/env python3.12
"""Build a minimal native pause OCI image from the staged, pinned pause port."""
import argparse,gzip,hashlib,io,json,subprocess,tarfile
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True);p.add_argument('--port',type=Path,required=True)
a=p.parse_args();work=a.work.resolve();port=a.port.resolve()
if work.exists() or not all(x.is_relative_to('/usr/obj') for x in [work,port]):p.error('new /usr/obj work directory and port path required')
def var(name):return subprocess.check_output(['make','-C',str(port),'-V',name],text=True).strip()
if var('PORTNAME')!='kubernetes-pause':p.error('kubernetes-pause port required')
src=Path(var('WRKSRC'));stage=Path(var('STAGEDIR'));binary=stage/'usr/local/libexec/kubernetes/pause'
kind=subprocess.check_output(['file','-b',str(binary)],text=True).strip()
if 'statically linked' not in kind or 'x86-64' not in kind:raise RuntimeError('expected static amd64 pause binary')
version=subprocess.check_output([str(binary),'-v'],text=True).strip();work.mkdir()
raw=io.BytesIO()
with tarfile.open(fileobj=raw,mode='w',format=tarfile.USTAR_FORMAT) as t:
 for name,mode in [('dev',0o755),('etc',0o755),('tmp',0o1777)]:
  i=tarfile.TarInfo(name);i.type=tarfile.DIRTYPE;i.mode=mode;t.addfile(i)
 for name,path,mode in [('pause',binary,0o755),('LICENSE',src/'LICENSE',0o644)]:
  i=tarfile.TarInfo(name);i.mode=mode;i.size=path.stat().st_size
  with path.open('rb') as f:t.addfile(i,f)
data=raw.getvalue();compressed=gzip.compress(data,mtime=0);root=work/'oci';(root/'blobs/sha256').mkdir(parents=True)
def encode(x):return json.dumps(x,sort_keys=True,separators=(',',':')).encode()
def blob(data,media):
 h=hashlib.sha256(data).hexdigest();(root/'blobs/sha256'/h).write_bytes(data);return {'digest':'sha256:'+h,'size':len(data),'mediaType':media}
layer=blob(compressed,'application/vnd.oci.image.layer.v1.tar+gzip')
config={'architecture':'amd64','os':'freebsd','config':{'User':'65535:65535','Entrypoint':['/pause'],'Env':['PATH=/'],'WorkingDir':'/','Labels':{'org.opencontainers.image.source':'https://github.com/dfr/kubernetes','org.opencontainers.image.revision':var('GH_TAGNAME'),'org.opencontainers.image.licenses':'Apache-2.0'}},'rootfs':{'type':'layers','diff_ids':['sha256:'+hashlib.sha256(data).hexdigest()]}}
cfg=blob(encode(config),'application/vnd.oci.image.config.v1+json')
manifest=blob(encode({'schemaVersion':2,'mediaType':'application/vnd.oci.image.manifest.v1+json','config':cfg,'layers':[layer]}),'application/vnd.oci.image.manifest.v1+json')
(root/'oci-layout').write_bytes(encode({'imageLayoutVersion':'1.0.0'}));(root/'index.json').write_bytes(encode({'schemaVersion':2,'manifests':[dict(manifest,annotations={'org.opencontainers.image.ref.name':'v1'},platform={'os':'freebsd','architecture':'amd64'})]}))
r={'scope':'minimal static pause image build; CNI/sandbox behavior and timing require guest qualification','manifest':manifest['digest'],'layer_compressed_bytes':len(compressed),'layer_uncompressed_bytes':len(data),'binary_sha256':hashlib.sha256(binary.read_bytes()).hexdigest(),'source_sha256':hashlib.sha256((src/'build/pause/linux/pause.c').read_bytes()).hexdigest(),'source_pin':var('GH_TAGNAME'),'binary_file':kind,'binary_version':version,'user':'65535:65535','members':['dev','etc','tmp','pause','LICENSE']}
(work/'image.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2))
