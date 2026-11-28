import ast,json,os,pathlib,re,stat,subprocess,sys,tempfile,unittest
D=pathlib.Path(__file__).parent
class Tests(unittest.TestCase):
 def run_case(self,optimized,kind):
  with tempfile.TemporaryDirectory() as td:
   root=pathlib.Path(td); repo=root/'repo';repo.mkdir();subprocess.run(['git','init','-q']+(['--object-format=sha256'] if kind=='sha256' else [])+[str(repo)],check=True)
   (repo/'sample').write_text('old\n')
   env={**os.environ,'GIT_AUTHOR_NAME':'Test','GIT_AUTHOR_EMAIL':'t@example.invalid','GIT_COMMITTER_NAME':'Test','GIT_COMMITTER_EMAIL':'t@example.invalid'}
   subprocess.run(['git','-C',str(repo),'add','sample'],check=True,env=env);subprocess.run(['git','-C',str(repo),'commit','-qm','test'],check=True,env=env)
   tree=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD^{tree}'],text=True).strip();commit=subprocess.check_output(['git','-C',str(repo),'rev-parse','HEAD'],text=True).strip()
   ports=root/'ports';port=ports/'sysutils/demo';(port/'files').mkdir(parents=True);(port/'Makefile').write_text('GH_TAGNAME= '+commit+'\n')
   if kind=='bad_path': patch='--- ../../escape\n+++ ../../escape\n@@ -1 +1 @@\n-old\n+new\n'
   else:patch='--- sample\n+++ sample\n@@ -1 +1 @@\n-'+('old' if kind in ('good','duplicate','sha256') else 'wrong')+'\n+new\n'
   (port/'files/patch-test').write_text(patch)
   report={'result':'PASS','forks':{'x':{'merge_preview':{'result':'TEXTUALLY_CLEAN','repository':str(repo/'.git'),'tree':tree},'ports':['sysutils/demo'],'fork_commit':('.*' if kind=='regex' else ('a'*40 if kind=='different' else commit))}}}
   if kind=='duplicate':
    import shutil
    shutil.copytree(port,ports/'other/demo');report['forks']['x']['ports'].append('other/demo')
   (root/'report.json').write_text(json.dumps(report));script=root/'check.py';script.write_text((D/'check-candidate-port-patches.py').read_text().replace("'/usr/obj'",repr(str(root))))
   cmd=[sys.executable]+(['-O'] if optimized else [])+[str(script),'--ports',str(ports),'--candidate-report',str(root/'report.json'),'--work',str(root/'work')]
   p=subprocess.run(cmd,text=True,capture_output=True); out=json.loads((root/'work/result.json').read_text());return p.returncode,out
 def test_failed_patch_cannot_pass(self):
  for opt in (False,True):
   code,out=self.run_case(opt,'bad_patch');self.assertNotEqual(code,0);self.assertEqual(out['result'],'FAIL');self.assertIn('patch failed',out['error'])
 def test_unsafe_path_rejected(self):
  for opt in (False,True):
   code,out=self.run_case(opt,'bad_path');self.assertNotEqual(code,0);self.assertIn('unsafe patch path',out['error'])
 def test_port_paths_reject_escape_and_symlinks(self):
  source=ast.parse((D/'check-candidate-port-patches.py').read_text())
  funcs=[x for x in source.body if isinstance(x,ast.FunctionDef) and x.name in ('require','port_path')]
  ns={'os':os,'re':re,'stat':stat};exec(compile(ast.Module(body=funcs,type_ignores=[]),'<candidate>','exec'),ns)
  with tempfile.TemporaryDirectory() as td:
   root=pathlib.Path(td);(root/'ok'/'p'/'files').mkdir(parents=True);(root/'ok'/'p'/'Makefile').write_text('')
   for name in ('../p','/etc/passwd','ok/..','ok/p/sub','ok//p'):
    with self.subTest(name=name),self.assertRaises(ValueError):ns['port_path'](root,name)
   (root/'alias').symlink_to(root/'ok',target_is_directory=True)
   with self.assertRaises(ValueError):ns['port_path'](root,'alias/p')
   (root/'ok'/'p'/'Makefile').unlink();(root/'ok'/'p'/'Makefile').symlink_to('/etc/passwd')
   with self.assertRaises(ValueError):ns['port_path'](root,'ok/p')
 def test_same_basename_ports_are_independent(self):
  for opt in (False,True):
   code,out=self.run_case(opt,'duplicate');self.assertEqual(code,0);self.assertEqual(set(out['ports']),{'sysutils/demo','other/demo'})
 def test_invalid_and_mismatched_commit_fail(self):
  for kind in ('regex','different'):
   for opt in (False,True):
    code,out=self.run_case(opt,kind);self.assertNotEqual(code,0);self.assertEqual(out['result'],'FAIL')
 def test_sha256_git_repository(self):
  for opt in (False,True):
   code,out=self.run_case(opt,'sha256');self.assertEqual(code,0);self.assertEqual(out['result'],'PASS')
 def test_fifo_makefile_rejected_without_read(self):
  source=ast.parse((D/'check-candidate-port-patches.py').read_text())
  funcs=[x for x in source.body if isinstance(x,ast.FunctionDef) and x.name in ('require','port_path')]
  ns={'os':os,'re':re,'stat':stat};exec(compile(ast.Module(body=funcs,type_ignores=[]),'<candidate>','exec'),ns)
  with tempfile.TemporaryDirectory() as td:
   root=pathlib.Path(td);(root/'sysutils'/'demo'/'files').mkdir(parents=True);os.mkfifo(root/'sysutils'/'demo'/'Makefile')
   with self.assertRaisesRegex(ValueError,'regular file'):ns['port_path'](root,'sysutils/demo')
 def test_valid_patch_passes(self):
  for opt in (False,True):
   code,out=self.run_case(opt,'good');self.assertEqual(code,0);self.assertEqual(out['result'],'PASS')
if __name__=='__main__':unittest.main()
