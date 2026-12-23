#!/usr/local/bin/python3.12
"""Disposable read-only, loopback-only OCI fixture registry; never uploads.

Extension of the run 28/29 probe-registry.py: the catalog also serves
5bsd/native-burner (built by build-burner-image.py; absolute folder, pinned digest).
"""
import argparse, hashlib, json, re, threading, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT=Path('/usr/obj/5BSD-kubernetes-upstream')
IMAGES={
 '5bsd/native-probe':('probe-images-r4-branded/oci-freebsd','ea21dcf744d640ec861110001a00579822eb60b67d04d720bca59068abd99515'),
 '5bsd/native-agnhost':('native-agnhost-image-r1/oci','6fdba7ac2010568c9cf4ae12b83285c2b692859bf0948dd870b4e1e76a11cff3'),
 '5bsd/pause':('pause-image-r1/oci','90ac5b274797fb7488bb6b5edcdcab4c206eed3f3cf480a9e961d48093fc94b5'),
 # absolute folder: ROOT/abs == abs
 '5bsd/native-burner':('/usr/obj/5BSD-burner-image-r3/oci','fe8078fd4fa8a6466f8a54eb653553a2e8a082861254ea4539a54a24cee2c950')}

def digest(data):return hashlib.sha256(data).hexdigest()
def build_catalog(images=None):
 result={}
 for name,(folder,expected) in (images or IMAGES).items():
  root=ROOT/folder; index=json.loads((root/'index.json').read_bytes()); entries=index['manifests']
  if len(entries)!=1 or entries[0]['digest']!='sha256:'+expected:raise ValueError('unexpected image index '+name)
  objects={}
  def add(desc):
   d=desc['digest']; h=d.removeprefix('sha256:')
   if not re.fullmatch('[0-9a-f]{64}',h) or d!='sha256:'+h:raise ValueError('bad digest')
   data=(root/'blobs'/'sha256'/h).read_bytes()
   if digest(data)!=h or len(data)!=desc['size']:raise ValueError('blob mismatch '+d)
   objects[d]=(data,desc['mediaType']);return data
  manifest=json.loads(add(entries[0]));config=json.loads(add(manifest['config']))
  for layer in manifest['layers']:add(layer)
  if config['architecture']!='amd64' or config['os']!='freebsd':raise ValueError('platform mismatch '+name)
  result[name]={'manifest':'sha256:'+expected,'config':manifest['config']['digest'],'objects':objects}
 return result

class Server(ThreadingHTTPServer):
 daemon_threads=True
 allow_reuse_address=False
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def do_HEAD(self):self.respond(False)
 def do_GET(self):self.respond(True)
 def respond(self,body):
  if self.path=='/v2/':data=b'{}';media='application/json';dg=None
  else:
   match=re.fullmatch(r'/v2/(5bsd/(?:native-probe|native-agnhost|pause|native-burner))/(manifests|blobs)/(sha256:[0-9a-f]{64})',self.path)
   if not match:self.send_error(404);return
   name,kind,dg=match.groups();image=self.server.catalog[name]
   if (kind=='manifests' and dg!=image['manifest']) or (kind=='blobs' and dg==image['manifest']) or dg not in image['objects']:self.send_error(404);return
   data,media=image['objects'][dg]
  self.send_response(200);self.send_header('Docker-Distribution-Api-Version','registry/2.0');self.send_header('Content-Type',media);self.send_header('Content-Length',str(len(data)))
  if dg:self.send_header('Docker-Content-Digest',dg)
  self.end_headers()
  if body:self.wfile.write(data)

def selftest(server):
 port=server.server_address[1];base='http://127.0.0.1:'+str(port)
 with urllib.request.urlopen(base+'/v2/',timeout=5) as response:assert response.read()==b'{}'
 checked=[]
 for name,item in server.catalog.items():
  for dg,(data,media) in item['objects'].items():
   kind='manifests' if dg==item['manifest'] else 'blobs';url=base+'/v2/'+name+'/'+kind+'/'+dg
   with urllib.request.urlopen(url,timeout=5) as response:
    actual=response.read();assert response.headers['Docker-Content-Digest']==dg and actual==data and 'sha256:'+digest(actual)==dg
   with urllib.request.urlopen(urllib.request.Request(url,method='HEAD'),timeout=5) as response:assert int(response.headers['Content-Length'])==len(data) and response.read()==b''
   checked.append(name+'/'+kind+'/'+dg)
 return checked

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--self-test',action='store_true');p.add_argument('--port',type=int,default=0);a=p.parse_args()
 if not 0<=a.port<=65535:p.error('invalid port')
 catalog=build_catalog();server=Server(('127.0.0.1',a.port),Handler);server.catalog=catalog
 if a.self_test:
  thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
  try:print(json.dumps({'result':'LOOPBACK_HTTP_READBACK_PASS','objects':selftest(server),'scope':'GET/HEAD and hashes only; guest reachability and runtime untested'},indent=2))
  finally:server.shutdown();server.server_close();thread.join()
 else:
  print(json.dumps({'listen':'127.0.0.1:'+str(server.server_address[1]),'images':{k:{'manifest':v['manifest'],'config_id':v['config']} for k,v in catalog.items()},'scope':'read-only loopback fixture; no authentication or TLS'}),flush=True)
  try:server.serve_forever()
  except KeyboardInterrupt:pass
  finally:server.server_close()
if __name__=='__main__':main()
