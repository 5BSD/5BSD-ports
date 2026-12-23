#!/usr/bin/env python3.12
"""Build the native CPU and memory burner OCI image from native-burner/burner.c.

Static amd64 FreeBSD binary, one deterministic layer, non-root user, no shell.
Like build-pause-image.py / build-probe-images.py it writes an OCI layout
(oci/) and image.json under a new /usr/obj work directory.  The host smoke
test (1 s, 2 threads; SIGTERM) runs before the image is assembled.
"""
import argparse,gzip,hashlib,io,json,os,signal,subprocess,tarfile,tempfile,time
from pathlib import Path
here=Path(__file__).resolve().parent
src=here/'native-burner'/'burner.c'
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--work',type=Path,required=True)
a=p.parse_args();work=a.work.resolve()
if not work.is_relative_to('/usr/obj') or work.exists():p.error('--work must be a new directory under /usr/obj')
work.mkdir(parents=True)
binary=work/'burner'
subprocess.run(['nice','-n','20','cc','-O2','-static','-Wall','-Wextra','-Werror','-Wl,--build-id=none','-o',str(binary),str(src),'-lpthread'],check=True)
kind=subprocess.check_output(['file','-b',str(binary)],text=True).strip()
if 'statically linked' not in kind or 'x86-64' not in kind or 'FreeBSD' not in kind:raise RuntimeError('expected static amd64 FreeBSD burner: '+kind)
# host smoke: CPU duration, anonymous and file-backed mappings, then SIGTERM
out=subprocess.run([str(binary),'--threads','2','--duration','1'],capture_output=True,text=True,timeout=30,check=True).stdout
if 'ready threads=2' not in out:raise RuntimeError('unexpected burner output '+out)
with tempfile.TemporaryDirectory(prefix='burner-memory-') as memdir:
 for kind,extra in [('anon',[]),('tmpfs',['--memory-dir',memdir])]:
  out=subprocess.run([str(binary),'--mode','idle','--memory-mib','4','--memory-kind',kind]+extra+['--duration','1'],capture_output=True,text=True,timeout=30,check=True).stdout
  if 'memory_mib=4 memory_kind='+kind not in out:raise RuntimeError('unexpected '+kind+' memory output '+out)
  if list(Path(memdir).iterdir()):raise RuntimeError('tmpfs backing file was not unlinked')
proc=subprocess.Popen([str(binary),'--threads','2'],stdout=subprocess.PIPE,text=True)
proc.stdout.readline();time.sleep(0.2);proc.send_signal(signal.SIGTERM)
if proc.wait(timeout=10)!=0:raise RuntimeError('burner did not exit 0 on SIGTERM')
raw=io.BytesIO()
with tarfile.open(fileobj=raw,mode='w',format=tarfile.USTAR_FORMAT) as t:
 for name,mode in [('dev',0o755),('etc',0o755),('tmp',0o1777)]:
  i=tarfile.TarInfo(name);i.type=tarfile.DIRTYPE;i.mode=mode;t.addfile(i)
 i=tarfile.TarInfo('burner');i.mode=0o755;i.size=binary.stat().st_size
 with binary.open('rb') as f:t.addfile(i,f)
data=raw.getvalue();compressed=gzip.compress(data,mtime=0);root=work/'oci';(root/'blobs/sha256').mkdir(parents=True)
def encode(x):return json.dumps(x,sort_keys=True,separators=(',',':')).encode()
def blob(d,media):
 h=hashlib.sha256(d).hexdigest();(root/'blobs/sha256'/h).write_bytes(d);return {'digest':'sha256:'+h,'size':len(d),'mediaType':media}
layer=blob(compressed,'application/vnd.oci.image.layer.v1.tar+gzip')
config={'architecture':'amd64','os':'freebsd','config':{'User':'65535:65535','Entrypoint':['/burner'],'Cmd':['--threads','1'],'Env':['PATH=/'],'WorkingDir':'/','Labels':{'org.opencontainers.image.title':'5bsd native burner'}},'rootfs':{'type':'layers','diff_ids':['sha256:'+hashlib.sha256(data).hexdigest()]}}
cfg=blob(encode(config),'application/vnd.oci.image.config.v1+json')
manifest=blob(encode({'schemaVersion':2,'mediaType':'application/vnd.oci.image.manifest.v1+json','config':cfg,'layers':[layer]}),'application/vnd.oci.image.manifest.v1+json')
(root/'oci-layout').write_bytes(encode({'imageLayoutVersion':'1.0.0'}))
(root/'index.json').write_bytes(encode({'schemaVersion':2,'manifests':[dict(manifest,annotations={'org.opencontainers.image.ref.name':'v1'},platform={'os':'freebsd','architecture':'amd64'})]}))
r={'scope':'static CPU burner image; host smoke only, never run under CRI-O/ocijail by this builder','manifest':manifest['digest'],'config':cfg['digest'],'layer_compressed_bytes':len(compressed),'layer_uncompressed_bytes':len(data),'binary_sha256':hashlib.sha256(binary.read_bytes()).hexdigest(),'source_sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'binary_file':kind,'user':'65535:65535','members':['dev','etc','tmp','burner']}
(work/'image.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2))
