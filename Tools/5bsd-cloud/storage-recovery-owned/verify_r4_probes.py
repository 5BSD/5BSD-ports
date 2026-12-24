#!/usr/local/bin/python3.12
"""Read-only verification of the fixed r4 OCI layouts and recorded source pins."""
import hashlib,importlib.util,json,tarfile
from pathlib import Path

TOOLS=Path('/usr/obj/5BSD-ports-k8s-integration-r2/Tools/5bsd-cloud')
root=Path('/usr/obj/5BSD-kubernetes-upstream/probe-images-r4-branded')
if hashlib.sha256((TOOLS/'oci_lab_graph.py').read_bytes()).hexdigest()!='f55d537b2b940ca5a86d4c3d9a96ea44572489661506e9dd0c7e43c484ceff2c':raise RuntimeError('graph verifier changed')
if hashlib.sha256((root/'images.json').read_bytes()).hexdigest()!='ffa8380a4932b91366b113e2ff19b396f4b803426719ec37b6ab7bd5b6830f70':raise RuntimeError('build record changed')
s=importlib.util.spec_from_file_location('graph',TOOLS/'oci_lab_graph.py');g=importlib.util.module_from_spec(s);s.loader.exec_module(g)
data=json.loads((root/'images.json').read_text())
def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as f:
  while b:=f.read(1048576):h.update(b)
 return h.hexdigest()
for name,digest in data['inputs_sha256'].items():
 if sha(Path(name))!=digest:raise RuntimeError('recorded source input changed: '+name)
result={'result':'PASS','scope':'source pins and OCI graph/filesystem bytes; no import or signature proof','platforms':{}}
for name in ('freebsd','linux'):
 record=data[name];layout=root/('oci-'+name);graph=g.verify_layout(layout,record['manifest'])
 manifest=json.loads((layout/'blobs/sha256'/record['manifest'].split(':')[1]).read_text())
 found={}
 for desc in manifest['layers']:
  layer=layout/'blobs/sha256'/desc['digest'].split(':')[1]
  with tarfile.open(layer,'r:*') as t:
   for entry in t:
    path=entry.name.lstrip('./')
    if path in ('probe','udp-probe'):
     if not entry.isfile() or path in found:raise RuntimeError('duplicate or non-file probe payload')
     h=hashlib.sha256();stream=t.extractfile(entry)
     while b:=stream.read(1048576):h.update(b)
     found[path]=h.hexdigest()
 if found!={'probe':record['binary_sha256'],'udp-probe':record['udp_binary_sha256']}:raise RuntimeError('payload hash mismatch')
 result['platforms'][name]={'manifest':record['manifest'],'platform':graph['images'][0]['platform'],'binary_sha256':found,'blob_digests':sorted([manifest['config']['digest']]+[item['digest'] for item in manifest['layers']])}
print(json.dumps(result,indent=2))
