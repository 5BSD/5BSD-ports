import importlib.util
from pathlib import Path
import subprocess, unittest, tempfile, os, json, sys
from unittest import mock
s=importlib.util.spec_from_file_location('routes',Path(__file__).with_name('native-peer-routes.py'))
m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
class Routes(unittest.TestCase):
 def test_scripts_are_syntactically_valid_and_bind_identity(self):
  linux,bsd=m.route_scripts('10.245.0.0/24','10.245.1.0/24','172.30.56.2','172.30.56.3','a'*64,'worker-qualification-r3')
  for script in (linux,bsd): subprocess.run(['sh','-n'],input=script,text=True,check=True)
  self.assertIn('sha256sum /etc/cni/net.d/10-native.conflist',linux)
  self.assertIn('test ! -L "$path"',linux);self.assertIn('test ! -L "$path"',bsd)
  self.assertIn('ip -4 route show exact 10.245.1.0/24',linux)
  self.assertIn("awk -v dest=10.245.0.0/24 '$1 == dest { print $2, $3, $6 }'",bsd)
  self.assertIn('test "$1" = 172.30.56.2',bsd)
 def test_rejects_invalid_networks(self):
  for args in [('10.245.0.0/23','10.245.1.0/24','172.30.56.2','172.30.56.3','a'*64,'worker'),
               ('10.245.0.0/24','10.245.1.0/24','172.30.56.2','172.30.57.3','a'*64,'worker'),
               ('10.245.0.0/24','10.245.1.0/24','172.30.56.2','172.30.56.3','bad','worker')]:
   with self.assertRaises(ValueError):m.route_scripts(*args)
class LinuxRouteBehavior(unittest.TestCase):
 def test_apply_is_idempotent_and_conflicts_fail_before_mutation(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d); tools=root/'tools';tools.mkdir(); (root/'marker').touch(); (root/'cni').write_text('fixture')
   commands={'python3':'exec /usr/local/bin/python3.12 "$@"', 'hostname':'echo linux-native-worker', 'stat':'echo 0:0:600', 'sha256sum':'echo '+('a'*64)+'  file',
             'ip':'case "$*" in *"address show"*) echo "inet 172.30.56.2/24";; *"-j -4 route show exact"*) if grep -q 172.30.56.99 "$ROUTE"; then echo \'[{"dst":"10.245.1.0/24","gateway":"172.30.56.99","dev":"cluster0","protocol":"static"}]\'; elif test -s "$ROUTE"; then echo \'[{"dst":"10.245.1.0/24","gateway":"172.30.56.3","dev":"cluster0","protocol":"static"}]\'; else echo \'[]\'; fi;; *"-j -4 route get"*) if test -s "$ROUTE"; then echo \'[{"gateway":"172.30.56.3","dev":"cluster0"}]\'; else echo \'[]\'; fi;; *"route show exact"*) cat "$ROUTE";; *"route add"*) echo "10.245.1.0/24 via 172.30.56.3 dev cluster0" > "$ROUTE";; esac',
             'netplan':':', 'networkctl':'if test "${DROP_ROUTE:-no}" = yes; then : > "$ROUTE"; fi', 'sleep':':'}
   for name,body in commands.items():
    f=tools/name;f.write_text('#!/bin/sh\n'+body+'\n');f.chmod(0o755)
   script,_=m.route_scripts('10.245.0.0/24','10.245.1.0/24','172.30.56.2','172.30.56.3','a'*64,'worker')
   script=script.replace('/etc/5bsd-cloud-disposable',str(root/'marker')).replace('/etc/cni/net.d/10-native.conflist',str(root/'cni')).replace('/etc/netplan/90-native-peer-pods.yaml',str(root/'netplan'))
   script=script.replace('= 0:0:644','= 0:0:600')
   route=root/'route';route.write_text('');env=dict(os.environ,PATH=str(tools)+':'+os.environ['PATH'],ROUTE=str(route))
   def run(mode): return subprocess.run(['sh','-s','--',mode],input=script,text=True,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   self.assertEqual(run('check').returncode,0);self.assertFalse((root/'netplan').exists());self.assertEqual(route.read_text(),'')
   self.assertEqual(run('apply').returncode,0);self.assertEqual(run('apply').returncode,0)
   route.write_text('10.245.1.0/24 via 172.30.56.3 dev cluster0 proto static\n')
   self.assertEqual(run('check').returncode,0);self.assertEqual(run('apply').returncode,0)
   # A networkd reload can delete the just-added route; it must never report success.
   env['DROP_ROUTE']='yes';script=script.replace('-lt 120','-lt 2')
   self.assertNotEqual(run('apply').returncode,0);self.assertEqual(route.read_text(),'')
   env.pop('DROP_ROUTE');script=script.replace('-lt 2','-lt 120');self.assertEqual(run('apply').returncode,0)
   route.write_text('10.245.1.0/24 via 172.30.56.99 dev cluster0\n')
   before=(root/'netplan').read_text();self.assertNotEqual(run('check').returncode,0);self.assertEqual((root/'netplan').read_text(),before)
   route.write_text(''); (root/'netplan').write_text('unexpected')
   self.assertNotEqual(run('check').returncode,0);self.assertEqual(route.read_text(),'')
   (root/'netplan').unlink();(root/'netplan').symlink_to(root/'marker')
   self.assertNotEqual(run('check').returncode,0);self.assertEqual(route.read_text(),'')
class BSDRouteBehavior(unittest.TestCase):
 def test_idempotence_and_conflicts(self):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d); tools=root/'tools'; tools.mkdir(); (root/'marker').touch(); route=root/'route';route.write_text('')
   commands={'hostname':'echo worker-qualification-r3', 'ifconfig':'echo "inet 172.30.56.3 netmask 0xffffff00"',
     'sysctl':'echo 1', 'pfctl':'echo "Status: Enabled"', 'stat':'echo 0:0:600',
     'netstat':'cat "$ROUTE"', 'route':'echo "10.245.0.0/24 172.30.56.2 UGS 7 1500 vtnet1 1" > "$ROUTE"'}
   for name,body in commands.items():
    f=tools/name;f.write_text('#!/bin/sh\n'+body+'\n');f.chmod(0o755)
   _,script=m.route_scripts('10.245.0.0/24','10.245.1.0/24','172.30.56.2','172.30.56.3','a'*64,'worker-qualification-r3')
   script=script.replace('/tests/5bsd-cloud-disposable',str(root/'marker')).replace('/etc/rc.conf.d/routing',str(root/'routing'))
   env=dict(os.environ,PATH=str(tools)+':'+os.environ['PATH'],ROUTE=str(route))
   def run(mode): return subprocess.run(['sh','-s','--',mode],input=script,text=True,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   self.assertEqual(run('check').returncode,0);self.assertFalse((root/'routing').exists())
   self.assertEqual(run('apply').returncode,0);self.assertEqual(run('apply').returncode,0)
   before=(root/'routing').read_text();route.write_text('10.245.0.0/24 172.30.56.99 UGS 7 1500 vtnet1 1\n')
   self.assertNotEqual(run('check').returncode,0);self.assertEqual((root/'routing').read_text(),before)
   route.write_text('10.245.0.0/24 172.30.56.2 UGS 7 1500 vtnet0 1\n')
   self.assertNotEqual(run('check').returncode,0);self.assertEqual((root/'routing').read_text(),before)
   route.write_text('10.245.0.0/24 172.30.56.2 U 7 1500 vtnet1 1\n')
   self.assertNotEqual(run('check').returncode,0)
   route.write_text('');(root/'routing').write_text('unexpected')
   self.assertNotEqual(run('check').returncode,0);self.assertEqual(route.read_text(),'')
   (root/'routing').unlink();(root/'routing').symlink_to(root/'marker')
   self.assertNotEqual(run('check').returncode,0);self.assertEqual(route.read_text(),'')
class RouteProtocol(unittest.TestCase):
 def run_protocol(self, fail_at=None, bad_node=False):
  with tempfile.TemporaryDirectory() as d:
   root=Path(d); worker=root/'worker'; cp=root/'cp'; peer=root/'peer'
   for directory in (worker,cp,peer):
    directory.mkdir();(directory/'known_hosts').write_text('hostkey')
   (worker/'id_ed25519').write_text('key'); key=root/'key';key.write_text('key')
   receipt=root/'receipt';receipt.write_text(json.dumps({'result':'CONFIGURED_NOT_TRAFFIC_QUALIFIED','local_only':True,
     'worker_hostkey_sha256':m.sha(worker/'known_hosts'),'node_cidr':'10.245.0.0/24','cluster_cidr':'10.245.0.0/16',
     'worker_ip':'172.30.56.2','cni_config_sha256':'a'*64}))
   args=['routes','--work',str(root/'work'),'--local-receipt',str(receipt),'--worker',str(worker),
    '--control-plane',str(cp),'--control-plane-key',str(key),'--peer',str(peer),'--peer-key',str(key),'--peer-cidr','10.245.1.0/24']
   calls=[]
   def run(args,**kwargs):
    cmd=args[-1];calls.append(cmd)
    if fail_at == len(calls): raise subprocess.CalledProcessError(1,args)
    if 'configmap' in cmd: obj={'data':{'ClusterConfiguration':'networking:\n  podSubnet: 10.245.0.0/16\n'}}
    elif 'get node' in cmd:
     linux='linux-native-worker' in cmd;name='linux-native-worker' if linux else '5bsd-native-worker'
     obj={'metadata':{'name':name},'spec':{'podCIDR':'10.245.0.0/24' if linux else '10.245.1.0/24'},
      'status':{'nodeInfo':{'operatingSystem':'linux' if linux else 'freebsd'},
      'addresses':[{'type':'InternalIP','address':('172.30.56.2' if linux else ('172.30.56.99' if bad_node else '172.30.56.3'))}]}}
    else: obj={}
    return subprocess.CompletedProcess(args,0,json.dumps(obj).encode(),b'')
   with mock.patch.object(sys,'argv',args),mock.patch.object(Path,'is_relative_to',return_value=True),mock.patch.object(m.subprocess,'run',side_effect=run):
    result=m.main()
   return result,calls,json.loads((root/'work'/'result.json').read_text())
 def test_preflights_both_sides_before_any_apply(self):
  rc,calls,receipt=self.run_protocol();self.assertEqual(rc,0);self.assertEqual(len(calls),7)
  self.assertIn('check',calls[3]);self.assertIn('check',calls[4]);self.assertIn('apply',calls[5]);self.assertIn('apply',calls[6])
  self.assertEqual(receipt['result'],'ROUTES_CONFIGURED_NOT_TRAFFIC_QUALIFIED')
 def test_wrong_peer_identity_prevents_mutation(self):
  rc,calls,_=self.run_protocol(bad_node=True);self.assertEqual(rc,1);self.assertEqual(len(calls),3)
 def test_second_preflight_failure_prevents_mutation(self):
  rc,calls,receipt=self.run_protocol(fail_at=5);self.assertEqual(rc,1);self.assertEqual(len(calls),5)
  self.assertEqual(receipt['stage'],'route-preflight')
 def test_partial_apply_is_recorded_without_false_success(self):
  rc,calls,receipt=self.run_protocol(fail_at=7);self.assertEqual(rc,1);self.assertEqual(len(calls),7)
  self.assertEqual(receipt['stage'],'5bsd-route');self.assertEqual(receipt['result'],'FAIL_INSPECT_BEFORE_RETRY')
if __name__=='__main__':unittest.main()
