"""Isolated storage fixture driver; live entry point intentionally remains disabled."""
import secrets
import ownership

class FixtureRun:
 def __init__(self,api,journal):self.api=api;self.journal=journal;self.owned=[]
 def start(self,objects):
  token=secrets.token_hex(16)
  self.owned=ownership.begin(self.journal,self.api.expected_uid,objects,self.api,token)
  return self.owned
 def restore(self):
  self.owned=ownership.resume(self.journal,self.api.expected_uid,self.api)
  return self.owned
 def validate_for_use(self,item):
  if item not in self.owned:raise ownership.OwnershipError('fixture not in owned set')
  return ownership.require_owned(self.api,item)
 def remove_and_verify(self,item,runtime_clean,timeout=180):
  if item not in self.owned:raise ownership.OwnershipError('fixture not in owned set')
  if item['kind']=='Pod':
   from runtime_cleanup import WorkerVerifier
   if not isinstance(runtime_clean,WorkerVerifier) or runtime_clean.evidence!=ownership.pod_evidence(self.journal,item):raise ownership.OwnershipError('worker verifier does not match Pod evidence')
   runtime_clean.verify_worker()
  ownership.cleanup(self.journal,self.api,item)
  ownership.verify_cleanup(self.journal,self.api,item,runtime_clean,timeout=timeout)
  self.owned.remove(item)
