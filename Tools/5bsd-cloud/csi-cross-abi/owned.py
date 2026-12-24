"""Fail-closed creation and object cleanup primitives. No driver deletion."""
import copy
from manifests import objects
LABEL='5bsd.io/csi-cross-owner'
class OwnershipError(RuntimeError): pass

def create_volume(journal,driver,token):
 name='csi-cross-'+token
 # Validate token before making a driver call.
 objects(token,'00000000-0000-0000-0000-000000000001')
 journal.append({'state':'volume-create-intent','name':name})
 result=driver.create(name)
 if not isinstance(result,dict) or result.get('name')!=name: raise OwnershipError('volume receipt mismatch')
 volume=result.get('volume_id')
 try: plan=objects(token,volume)
 except (ValueError,TypeError) as exc: raise OwnershipError('invalid volume receipt') from exc
 journal.append({'state':'volume-created','name':name,'volume_id':volume,'retained':True})
 return plan

def create_object(journal,api,obj,token):
 objects(token,'00000000-0000-0000-0000-000000000001')
 obj=copy.deepcopy(obj);m=obj['metadata']; labels=m.setdefault('labels',{})
 if obj['kind'] not in ('Pod','PersistentVolume','PersistentVolumeClaim') or not m.get('name','').startswith('csi-cross-'+token) or (obj['kind']=='PersistentVolume' and m.get('namespace','')) or (obj['kind']!='PersistentVolume' and m.get('namespace')!='default'): raise OwnershipError('invalid object scope')
 if LABEL in labels: raise OwnershipError('reserved label')
 labels[LABEL]=token
 # PV is cluster scoped, PVC/Pod namespaced.
 namespace=m.get('namespace','')
 intent={'state':'creating','kind':obj['kind'],'namespace':namespace,'name':m['name'],'owner':token}
 journal.append(intent)
 created=api.create(obj); observed=created.get('metadata',{})
 if created.get('kind')!=obj['kind'] or observed.get('name')!=m['name'] or observed.get('namespace','')!=namespace or observed.get('labels',{}).get(LABEL)!=token or not observed.get('uid'): raise OwnershipError('object receipt mismatch')
 record=dict(intent,state='created',uid=observed['uid']);journal.append(record);return record

def delete_object(journal,api,record):
 obj=api.get(record['kind'],record['namespace'],record['name']);m=obj.get('metadata',{})
 if record.get('state')!='created' or obj.get('kind')!=record['kind'] or m.get('name')!=record['name'] or m.get('namespace','')!=record['namespace'] or m.get('uid')!=record['uid'] or m.get('labels',{}).get(LABEL)!=record['owner']: raise OwnershipError('object ownership changed')
 journal.append(dict(record,state='deleting'))
 api.delete(record['kind'],record['namespace'],record['name'],{'apiVersion':'v1','kind':'DeleteOptions','preconditions':{'uid':record['uid']}})
 journal.append(dict(record,state='delete-accepted'))
 # Absence and Pod CRI/IPAM checks must be recorded separately before further cleanup.
