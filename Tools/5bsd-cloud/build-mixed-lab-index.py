#!/usr/bin/env python3.12
"""Combine two verified existing OCI image layouts; never build or publish images."""
import argparse,json,shutil
from pathlib import Path
from oci_lab_graph import *
def build(native,linux,native_digest,linux_digest,work):
 if work.exists():raise ValueError('new output required')
 inputs=[(Path(native),'freebsd',native_digest),(Path(linux),'linux',linux_digest)];verified=[]
 for path,osname,pin in inputs:
  g=verify_layout(path,pin)
  if g['images'][0]['platform']['os']!=osname:raise ValueError('input OS mismatch')
  verified.append(g)
 if verified[0]['images'][0]['platform']['architecture']!=verified[1]['images'][0]['platform']['architecture']:raise ValueError('input architecture mismatch')
 work.mkdir(mode=0o700);layout=work/'oci';(layout/'blobs/sha256').mkdir(parents=True)
 children=[]
 for (source,_,_),graph in zip(inputs,verified):
  for d in graph['blobs'].values():
   dest=blob_path(layout,d)
   if not dest.exists():
    with blob_path(source,d).open('rb') as src,dest.open('xb') as dst:shutil.copyfileobj(src,dst,1024**2)
   load_blob(layout,d)
  child={k:graph['root'][k] for k in ('mediaType','size','digest')};child['platform']=graph['images'][0]['platform'];children.append(child)
 index=canonical({'schemaVersion':2,'mediaType':INDEX,'manifests':children});top=descriptor(index,INDEX);blob_path(layout,top).write_bytes(index)
 top['annotations']={'org.opencontainers.image.ref.name':'v1'}
 (layout/'oci-layout').write_bytes(canonical({'imageLayoutVersion':'1.0.0'}));(layout/'index.json').write_bytes(canonical({'schemaVersion':2,'manifests':[top]}))
 graph=verify_layout(layout,top['digest'],mixed=True)
 for (source,_,pin),old in zip(inputs,verified):
  if verify_layout(source,pin)!=old:raise ValueError('input graph changed')
 receipt={'result':'LAYOUT_VERIFIED_NOT_PUBLISHED','root_digest':top['digest'],'images':graph['images'],'blobs':graph['blobs'],'inputs':[{'layout':str(p),'digest':pin} for p,_,pin in inputs]}
 (work/'result.json').write_bytes(canonical(receipt));return receipt
if __name__=='__main__':
 p=argparse.ArgumentParser(description=__doc__)
 for key in ('native','linux','work'):p.add_argument('--'+key,type=Path,required=True)
 for key in ('native-digest','linux-digest'):p.add_argument('--'+key,required=True)
 a=p.parse_args()
 if not all(x.resolve().is_relative_to('/usr/obj') for x in (a.native,a.linux,a.work)):p.error('lab input/output paths must be under /usr/obj')
 print(json.dumps(build(a.native,a.linux,a.native_digest,a.linux_digest,a.work),indent=2))
