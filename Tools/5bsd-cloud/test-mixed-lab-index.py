import hashlib,importlib.util,io,json,tempfile,unittest
from pathlib import Path
import oci_lab_graph as g
spec=importlib.util.spec_from_file_location('builder',Path(__file__).with_name('build-mixed-lab-index.py'));b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
def fixture(path,osname,arch='amd64'):
 (path/'blobs/sha256').mkdir(parents=True)
 def put(raw,media):
  d=g.descriptor(raw,media);g.blob_path(path,d).write_bytes(raw);return d
 layer=put(b'fixture layer bytes '+osname.encode(),'application/vnd.oci.image.layer.v1.tar')
 config=put(g.canonical({'os':osname,'architecture':arch,'rootfs':{'type':'layers','diff_ids':[layer['digest']]}}),g.CONFIG)
 top=put(g.canonical({'schemaVersion':2,'mediaType':g.MANIFEST,'config':config,'layers':[layer]}),g.MANIFEST);top['annotations']={'org.opencontainers.image.ref.name':'v1'}
 (path/'oci-layout').write_bytes(g.canonical({'imageLayoutVersion':'1.0.0'}));(path/'index.json').write_bytes(g.canonical({'schemaVersion':2,'manifests':[top]}));return top
class GraphTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name);self.native=self.root/'native';self.linux=self.root/'linux';self.n=fixture(self.native,'freebsd');self.l=fixture(self.linux,'linux')
 def build(self,name='out'):return b.build(self.native,self.linux,self.n['digest'],self.l['digest'],self.root/name)
 def test_deterministic_complete_index(self):
  a=self.build();c=self.build('second');self.assertEqual(a,c);self.assertEqual({i['platform']['os'] for i in a['images']},{'freebsd','linux'});self.assertEqual(len(a['blobs']),7)
 def test_missing_layer_not_metadata_only_success(self):
  graph=g.verify_layout(self.native);layer=next(d for d in graph['blobs'].values() if d['mediaType'] in g.LAYERS);g.blob_path(self.native,layer).unlink()
  with self.assertRaises(FileNotFoundError):self.build()
  self.assertFalse((self.root/'out').exists())
 def test_corrupt_blob_and_external_digest(self):
  with self.assertRaisesRegex(ValueError,'external'):b.build(self.native,self.linux,'sha256:'+'0'*64,self.l['digest'],self.root/'out')
  g.blob_path(self.native,self.n).write_bytes(b'corrupt')
  with self.assertRaises(ValueError):self.build()
 def test_mismatched_architecture(self):
  other=self.root/'arm';d=fixture(other,'linux','arm64')
  with self.assertRaisesRegex(ValueError,'architecture'):b.build(self.native,other,self.n['digest'],d['digest'],self.root/'out')
 def test_descriptor_platform_lie(self):
  self.build();layout=self.root/'out/oci';root=json.loads((layout/'index.json').read_bytes());d=root['manifests'][0];idx=json.loads(g.blob_path(layout,d).read_bytes());idx['manifests'][0]['platform']['os']='linux';raw=g.canonical(idx);replacement=g.descriptor(raw,g.INDEX);g.blob_path(layout,replacement).write_bytes(raw);replacement['annotations']=d['annotations'];root['manifests']=[replacement];(layout/'index.json').write_bytes(g.canonical(root))
  with self.assertRaisesRegex(ValueError,'platform'):g.verify_layout(layout,mixed=True)
 def test_valid_hashes_cannot_hide_wrong_rootfs_diffid(self):
  layout=self.native;manifest=json.loads(g.blob_path(layout,self.n).read_bytes());cfg=json.loads(g.blob_path(layout,manifest['config']).read_bytes());cfg['rootfs']['diff_ids']=['sha256:'+'0'*64]
  raw=g.canonical(cfg);cd=g.descriptor(raw,g.CONFIG);g.blob_path(layout,cd).write_bytes(raw);manifest['config']=cd;raw=g.canonical(manifest);top=g.descriptor(raw,g.MANIFEST);g.blob_path(layout,top).write_bytes(raw);top['annotations']=self.n['annotations'];(layout/'index.json').write_bytes(g.canonical({'schemaVersion':2,'manifests':[top]}))
  with self.assertRaisesRegex(ValueError,'diff_id'):g.verify_layout(layout,top['digest'])
 def test_publication_all_only_for_index(self):
  self.assertNotIn('--all',g.copy_command('/tmp/layout','docker://dest',False));self.assertIn('--all',g.copy_command('/tmp/layout','docker://dest',True));self.assertIn('--preserve-digests',g.copy_command('/tmp/layout','docker://dest',True))
 def test_registry_checks_every_child_and_layer(self):
  self.build();layout=self.root/'out/oci';graph=g.verify_layout(layout,mixed=True);calls=[]
  def opener(req,timeout):
   calls.append(req.full_url);digest=req.full_url.rsplit('/',1)[1];d=graph['root'] if digest=='tag' else graph['blobs'][digest];return io.BytesIO(g.blob_path(layout,d).read_bytes())
  result=g.verify_registry_graph('http://registry','5bsd/test','tag',graph,opener);self.assertEqual(set(result),set(graph['blobs']));self.assertEqual(len(calls),8)
  bad=next(d for d in graph['blobs'].values() if d['mediaType'] in g.LAYERS)['digest']
  def corrupt(req,timeout):return io.BytesIO(b'bad') if req.full_url.endswith(bad) else opener(req,timeout)
  with self.assertRaises(ValueError):g.verify_registry_graph('http://registry','5bsd/test','tag',graph,corrupt)
 def test_stream_rejects_overlong_and_truncated(self):
  d=g.descriptor(b'abc',g.CONFIG)
  for raw in (b'ab',b'abcd',b'xyz'):
   with self.assertRaises(ValueError):g.verify_stream(io.BytesIO(raw),d)
if __name__=='__main__':unittest.main()
