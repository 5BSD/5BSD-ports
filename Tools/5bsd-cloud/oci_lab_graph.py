"""Strict, bounded OCI lab graph verification; no registry operations."""
import gzip,hashlib,json,re,stat
from pathlib import Path
MANIFEST='application/vnd.oci.image.manifest.v1+json'
INDEX='application/vnd.oci.image.index.v1+json'
CONFIG='application/vnd.oci.image.config.v1+json'
LAYERS={'application/vnd.oci.image.layer.v1.tar','application/vnd.oci.image.layer.v1.tar+gzip'}
MAX_BLOB=8*1024**3
MAX_JSON=4*1024**2

def canonical(value):return (json.dumps(value,sort_keys=True,separators=(',',':'))+'\n').encode()
def descriptor(data,media):return {'mediaType':media,'size':len(data),'digest':'sha256:'+hashlib.sha256(data).hexdigest()}
def check_descriptor(d):
 if not isinstance(d,dict) or not re.fullmatch('sha256:[0-9a-f]{64}',d.get('digest','')) or type(d.get('size')) is not int or not 0<=d['size']<=MAX_BLOB:raise ValueError('invalid blob descriptor')
 if d.get('urls') or d.get('data'):raise ValueError('external/embedded blobs unsupported')
def verify_stream(stream,d):
 check_descriptor(d);h=hashlib.sha256();size=0
 while True:
  chunk=stream.read(min(1024**2,d['size']-size+1))
  if not chunk:break
  size+=len(chunk)
  if size>d['size']:raise ValueError('blob exceeds descriptor size')
  h.update(chunk)
 if size!=d['size'] or 'sha256:'+h.hexdigest()!=d['digest']:raise ValueError('blob size/digest mismatch')
def blob_path(layout,d):return layout/'blobs/sha256'/d['digest'].split(':')[1]
def load_blob(layout,d,json_blob=False):
 check_descriptor(d);path=blob_path(layout,d)
 if not stat.S_ISREG(path.lstat().st_mode):raise ValueError('blob must be regular, not symlink')
 with path.open('rb') as f:verify_stream(f,d)
 if json_blob:
  if d['size']>MAX_JSON:raise ValueError('JSON blob too large')
  raw=path.read_bytes()
  if descriptor(raw,d['mediaType'])['digest']!=d['digest']:raise ValueError('JSON changed during read')
  return json.loads(raw)
def read_metadata(path):
 if path.stat().st_size>MAX_JSON:raise ValueError('layout metadata too large')
 return json.loads(path.read_bytes())
def verify_layout(layout,expected=None,mixed=False):
 layout=Path(layout)
 if read_metadata(layout/'oci-layout')!={'imageLayoutVersion':'1.0.0'}:raise ValueError('unsupported layout')
 root=read_metadata(layout/'index.json')
 if root.get('schemaVersion')!=2 or len(root.get('manifests',[]))!=1:raise ValueError('one tagged root required')
 top=root['manifests'][0];check_descriptor(top)
 if expected is not None and top['digest']!=expected:raise ValueError('external root digest mismatch')
 if top.get('annotations',{}).get('org.opencontainers.image.ref.name')!='v1':raise ValueError('v1 source reference required')
 graph={};images=[]
 def read(d,js=False):
  check_descriptor(d)
  prior=graph.get(d['digest'])
  if not prior and sum(x['size'] for x in graph.values())+d['size']>32*1024**3:raise ValueError('graph exceeds 32 GiB bound')
  if prior and (prior['size'],prior['mediaType'])!=(d['size'],d['mediaType']):raise ValueError('conflicting shared descriptor')
  graph[d['digest']]=dict(d);return load_blob(layout,d,js)
 children=[top]
 if mixed:
  if top['mediaType']!=INDEX:raise ValueError('mixed fixture requires OCI index')
  idx=read(top,True)
  if idx.get('schemaVersion')!=2 or idx.get('mediaType')!=INDEX or len(idx.get('manifests',[]))!=2:raise ValueError('exactly two image children required')
  children=idx['manifests']
 elif top['mediaType']!=MANIFEST:raise ValueError('single image manifest required')
 for child in children:
  if child.get('mediaType')!=MANIFEST:raise ValueError('nested/non-OCI child unsupported')
  manifest=read(child,True)
  if manifest.get('schemaVersion')!=2 or manifest.get('mediaType')!=MANIFEST or manifest.get('config',{}).get('mediaType')!=CONFIG:raise ValueError('invalid image manifest')
  cfg=read(manifest['config'],True);platform={k:cfg.get(k) for k in ('os','architecture')}
  if platform['os'] not in ('freebsd','linux') or platform['architecture'] not in ('amd64','arm64') or cfg.get('variant'):raise ValueError('unsupported image platform')
  if 'platform' in child and child['platform']!=platform:raise ValueError('descriptor/config platform mismatch')
  if mixed and 'platform' not in child:raise ValueError('index child platform missing')
  layers=manifest.get('layers');diffids=cfg.get('rootfs',{}).get('diff_ids')
  if not isinstance(layers,list) or not 0<=len(layers)<=128 or (mixed and not layers) or cfg.get('rootfs',{}).get('type')!='layers' or not isinstance(diffids,list) or len(diffids)!=len(layers) or any(not isinstance(x,str) or not re.fullmatch('sha256:[0-9a-f]{64}',x) for x in diffids):raise ValueError('invalid layer/rootfs structure')
  for layer,diffid in zip(layers,diffids):
   if layer.get('mediaType') not in LAYERS:raise ValueError('unsupported layer media')
   read(layer)
   # Bind rootfs diff_ids to actual decompressed bytes, without extraction.
   opener=gzip.open if layer['mediaType'].endswith('+gzip') else open
   with opener(blob_path(layout,layer),'rb') as stream:
    h=hashlib.sha256();size=0
    while True:
     chunk=stream.read(1024**2)
     if not chunk:break
     size+=len(chunk)
     if size>MAX_BLOB:raise ValueError('uncompressed layer exceeds bound')
     h.update(chunk)
   if 'sha256:'+h.hexdigest()!=diffid:raise ValueError('rootfs diff_id mismatch')
  images.append({'descriptor':dict(child),'platform':platform,'config_digest':manifest['config']['digest']})
 if mixed and ({i['platform']['os'] for i in images}!={'freebsd','linux'} or len({i['platform']['architecture'] for i in images})!=1 or len({i['config_digest'] for i in images})!=2):raise ValueError('distinct native/Linux same-arch images required')
 return {'root':top,'images':images,'blobs':graph}

def copy_command(layout,destination,mixed):
 return ['skopeo','copy']+(['--all'] if mixed else [])+['--preserve-digests','--dest-tls-verify=false','oci:'+str(layout)+':v1',destination]

def verify_registry_graph(base,repository,tag,graph,opener,manifest_output=None):
 from urllib.request import Request
 top=graph['root'];request=Request(base+'/v2/'+repository+'/manifests/'+tag,headers={'Accept':top['mediaType']})
 with opener(request,timeout=30) as response:
  raw=response.read(top['size']+1)
 import io
 verify_stream(io.BytesIO(raw),top)
 if manifest_output is not None:Path(manifest_output).write_bytes(raw)
 readback={}
 for digest,d in graph['blobs'].items():
  kind='manifests' if d['mediaType'] in (INDEX,MANIFEST) else 'blobs'
  request=Request(base+'/v2/'+repository+'/'+kind+'/'+digest,headers={'Accept':d['mediaType']})
  with opener(request,timeout=60) as response:verify_stream(response,d)
  readback[digest]={'size':d['size'],'mediaType':d['mediaType'],'result':'HASH_VERIFIED'}
 return readback
