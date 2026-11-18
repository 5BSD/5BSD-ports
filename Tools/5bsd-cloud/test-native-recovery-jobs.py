#!/usr/bin/env python3.12
"""Check Job acceptance, including the observed completed-Pod/failed-Job case."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--runner',type=Path,required=True)
p.add_argument('--failed-job',type=Path,required=True)
p.add_argument('--work',type=Path,required=True)
a=p.parse_args();w=a.work.resolve()
if w.exists() or not w.is_relative_to('/usr/obj'):p.error('new /usr/obj work required')
w.mkdir(mode=0o700);source=a.runner.read_text()
node=next(x for x in ast.parse(source).body if isinstance(x,ast.FunctionDef) and x.name=='job_complete')
env={'json':json};exec(compile(ast.Module(body=[node],type_ignores=[]),str(a.runner),'exec'),env)
cases=[('pending',{},False),('pod_succeeded_only',{'succeeded':1},False),('complete',{'succeeded':1,'conditions':[{'type':'Complete','status':'True'}]},True),('false_complete',{'succeeded':1,'conditions':[{'type':'Complete','status':'False'}]},False),('failure_target',{'succeeded':1,'conditions':[{'type':'FailureTarget','status':'True'}]},'error'),('pod_failed',{'failed':1},'error'),('live_deadline_failure',json.loads(a.failed_job.read_text())['status'],'error')]
results=[]
for name,status,expected in cases:
 try:actual=env['job_complete'](status)
 except RuntimeError:actual='error'
 if actual!=expected:raise AssertionError((name,actual,expected))
 results.append({'case':name,'result':'PASS'})
r={'result':'PASS','scope':'Job acceptance logic, including retained live failed-Job fixture; not live service recovery','runner_sha256':hashlib.sha256(source.encode()).hexdigest(),'failed_job_sha256':hashlib.sha256(a.failed_job.read_bytes()).hexdigest(),'cases':results}
(w/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(r,indent=2))
