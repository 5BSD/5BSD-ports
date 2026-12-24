#!/usr/bin/env python3.12
"""Offline fixtures: fake compiler executable only, no Go/C compiler or PF."""
import importlib.util,json,os,subprocess,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).parent

def module(name):
    spec=importlib.util.spec_from_file_location(name,HERE/(name+'.py'));m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m);return m
n=module('proxy-native-provenance');b=module('build-kube-proxy-package');cc=module('proxy-native-cc')

class Native(unittest.TestCase):
 def test_revision7_remains_default_native_requires8(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d);(p/'Makefile').write_text('PORTREVISION=7\n');self.assertEqual(b.validate_candidate_revision(p,7),7)
   with self.assertRaises(ValueError):b.validate_candidate_revision(p,7,True)
   (p/'Makefile').write_text('PORTREVISION=8\n');self.assertEqual(b.validate_candidate_revision(p,8,True),8)
   with self.assertRaises(ValueError):b.validate_candidate_revision(p,8)
 def test_native_test_cannot_be_missing_or_skipped(self):
  required=b.P1_TESTS|n.NATIVE_TESTS
  def log(names):
   events=[]
   for test in sorted(names):
    for action in ('run','pass'):events.append({'Package':b.PF_PACKAGE,'Test':test,'Action':action})
   events.append({'Package':b.PF_PACKAGE,'Action':'pass'})
   return '\n'.join(json.dumps(e) for e in events)
  self.assertEqual(len(b.verify_go_tests(log(required),required=required)),27)
  with self.assertRaises(ValueError):b.verify_go_tests(log(required-{'TestUDPConditionalNativeLayout'}),required=required)
  with self.assertRaises(ValueError):b.verify_go_tests(log(required).replace('"Action": "pass"','"Action": "skip"',1),required=required)
  self.assertEqual(len(b.verify_go_tests(log(b.P1_TESTS))),17)
 def test_dependency_and_link_trace_fail_closed(self):
  self.assertEqual(n.parse_dependencies('o: /tmp/a.c \\\n /tmp/header\\ name.h\n'),['/tmp/a.c','/tmp/header name.h'])
  self.assertEqual(n.parse_link_trace('/sysroot/lib.a(member.o)\n/work/go.o\n'),['/sysroot/lib.a','/work/go.o'])
  for text in ('','not-an-absolute-path\n'):
   with self.assertRaises(ValueError):n.parse_link_trace(text)
  with self.assertRaises(ValueError):n.parse_dependencies('no target')
 def test_relative_link_paths_require_recorded_cwd_and_existing_file(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);(root/'go.o').write_bytes(b'fixture object');(root/'lib.a').write_bytes(b'fixture archive')
   self.assertEqual(n.parse_link_trace('go.o\nlib.a(member.o)\n',root),[str(root/'go.o'),str(root/'lib.a')])
   for text in ('warning: diagnostic','missing.o','<internal>'):
    with self.assertRaisesRegex(ValueError,'existing file'):n.parse_link_trace(text,root)
   with self.assertRaisesRegex(ValueError,'recorded cwd'):n.parse_link_trace('go.o')
 def test_bridge_names_match_actual_archived_manifest(self):
  archive=json.loads(Path('/usr/obj/5BSD-kubernetes-upstream/pf-udp-native-bridge-source-r1/provenance.archive.json').read_text())
  names={'udp_conditional.go','udp_conditional_freebsd.go','udp_conditional_unsupported.go','udp_conditional_test.go','udp_conditional_freebsd_test.go'}
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);target=root/'pkg/proxy/pf';target.mkdir(parents=True)
   for path,digest in archive['inputs'].items():
    if Path(path).name in names:
     n.pinned(path,digest);(target/Path(path).name).write_bytes(Path(path).read_bytes())
   proof=n.source_identity(root,{'archive':archive});self.assertEqual({Path(p).name for p in proof},names)
   (target/'udp_conditional.go').write_text('changed')
   with self.assertRaisesRegex(ValueError,'identity changed'):n.source_identity(root,{'archive':archive})
 def test_probe_classification_does_not_hide_actual_link(self):
  self.assertEqual(cc.classify(['-x','c','-','-c','-o','/dev/null']),'probe')
  self.assertEqual(cc.classify(['-v','a.o','-o','program']),'link')
  self.assertEqual(cc.classify(['-c','a.c','-o','a.o']),'compile')
 def test_unfinished_missing_or_changed_trace(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d)
   with self.assertRaisesRegex(ValueError,'no actual'):n.verify_trace_records(root,{})
   (root/'bad.json').write_text('{"complete":false,"exit_status":0}')
   with self.assertRaisesRegex(ValueError,'incomplete'):n.verify_trace_records(root,{})
 def test_wrapper_collects_actual_fixture_dependencies_and_link_inputs(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);trace=root/'trace';trace.mkdir();header=root/'sysroot/usr/include/net/pfvar.h';header.parent.mkdir(parents=True);header.write_text('fixture K1 header')
   library=root/'sysroot/lib/libfixture.a';library.parent.mkdir();library.write_bytes(b'fixture library')
   source=root/'generated.c';source.write_text('static int udp_cond_apply; DIOCUDPSTATECOND /* fixture, not C */')
   compiler=root/'fake-compiler';compiler.write_text('#!/usr/bin/env python3.12\nimport sys,pathlib,os\na=sys.argv[1:]\nif "-MF" in a:pathlib.Path(a[a.index("-MF")+1]).write_text("out: "+os.environ["FIXTURE_SOURCE"]+" "+os.environ["FIXTURE_HEADER"]+"\\n")\nif "-Wl,-t" in a:print(os.environ["FIXTURE_LIBRARY"])\nif "-o" in a:pathlib.Path(a[a.index("-o")+1]).write_bytes(b"fixture output")\n');compiler.chmod(0o755)
   config={'schema':1,'compiler':str(compiler),'compiler_sha256':n.sha(compiler),'sysroot':str(root/'sysroot'),'trace':str(trace),'allowed_roots':[str(root)],'wrapper_sha256':n.sha(HERE/'proxy-native-cc.py'),'helper_sha256':n.sha(HERE/'proxy-native-provenance.py'),'baseline_inputs':{str(header):n.sha(header),str(library):n.sha(library)}}
   cp=root/'config.json';cp.write_text(json.dumps(config));env=dict(os.environ,FIVEBSD_NATIVE_CC_CONFIG=str(cp),FIVEBSD_NATIVE_CC_CONFIG_SHA256=n.sha(cp),FIXTURE_SOURCE=str(source),FIXTURE_HEADER=str(header),FIXTURE_LIBRARY=str(library))
   wrapper=['python3.12',str(HERE/'proxy-native-cc.py')]
   for args in (['-c',str(source),'-o',str(root/'a.o')],[str(root/'a.o'),'-o',str(root/'program')]):
    r=subprocess.run(wrapper+args,env=env,capture_output=True,text=True,timeout=60);self.assertEqual(r.returncode,0,r.stderr)
   proof=n.verify_trace_records(trace,config);self.assertEqual(proof['compile_calls'],1);self.assertEqual(proof['link_calls'],1);self.assertEqual(proof['native_translation_units'],1)
   source.unlink();(root/'a.o').unlink();self.assertEqual(n.verify_trace_records(trace,config)['records'],2)
   stored=next((trace/'objects').iterdir());stored.write_bytes(b'changed')
   with self.assertRaisesRegex(ValueError,'identity changed'):n.verify_trace_records(trace,config)
 def test_concurrent_archive_publication_never_exposes_partial_files(self):
  from concurrent.futures import ThreadPoolExecutor
  import threading
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);source=root/'shared-header';source.write_bytes(b'x'*(1024*1024));directory=root/'objects';digest=n.sha(source);barrier=threading.Barrier(8)
   def publish(_):barrier.wait();return cc.publish(source,directory,digest)
   with ThreadPoolExecutor(max_workers=8) as pool:paths=list(pool.map(publish,range(8)))
   self.assertEqual(len(set(paths)),1);self.assertEqual(n.sha(paths[0]),digest)
   self.assertEqual(list(directory.iterdir()),[paths[0]])
 def test_expanded_clean_environment_preserves_port_flags(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);makefile=root/'Makefile'
   makefile.write_text('GO_ENV=GOTOOLCHAIN=local CGO_ENABLED=1 CGO_CFLAGS=--sysroot=/fixture\nGO_BUILDFLAGS=-trimpath -ldflags preserved-version\ndo-build do-test:\n\t/usr/bin/env -i ${GO_ENV} go ${GO_BUILDFLAGS}\n')
   config=root/'cc.json';config.write_text('{}');wrapper=root/'wrapper';wrapper.touch()
   args,proof=n.resolved_environment(['make','-f',str(makefile)],os.environ,root,{'sysroot':'/fixture'},config,wrapper)
   self.assertIn('preserved-version',proof['original_go_buildflags'])
   for target,item in proof['commands'].items():
    text=Path(item['path']).read_text();self.assertIn('GOTOOLCHAIN=local',text);self.assertIn('FIVEBSD_NATIVE_CC_CONFIG=',text);self.assertIn('GOTMPDIR='+str(root/'native-tmp'),text);self.assertIn('GOCACHE='+str(root/'native-go-cache'),text)
   collector=root/'environment.py';collector.write_text('import os,json; print(json.dumps({k:os.environ[k] for k in '+repr(list(proof['variables']))+'}))')
   with makefile.open('a') as f:f.write('check-env:\n\t@/usr/bin/env -i ${GO_ENV} /usr/local/bin/python3.12 '+str(collector)+'\n')
   actual=json.loads(subprocess.check_output([*args,'check-env'],text=True));self.assertEqual(actual,proof['variables'])
 def test_header_mismatch_and_outside_roots(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'header';p.write_text('old header')
   with self.assertRaisesRegex(ValueError,'identity changed'):n.pinned(p,'0'*64)
   with self.assertRaisesRegex(ValueError,'outside'):n.accepted_input(p,[str(Path(d)/'sysroot')])
 def test_incomplete_stage_rejected_before_commands(self):
  # objpath is replaced only for this private fixture; no host filesystem gate changes.
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);config={'schema':1}
   for name in ('stage_record','candidate_record','archive_manifest'):
    p=root/name;p.write_text('{"result":"RUNNING"}');config[name]=str(p);config[name+'_sha256']=n.sha(p)
   path=root/'config';path.write_text(json.dumps(config));old=n.objpath;n.objpath=lambda p:Path(p).resolve()
   try:
    with self.assertRaisesRegex(ValueError,'stage incomplete'):n.verify_inputs(path,n.sha(path))
   finally:n.objpath=old

if __name__=='__main__':unittest.main()
