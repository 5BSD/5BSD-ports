"""Pure manifest construction; does not create or delete cluster objects."""
import re, uuid
NODE='5bsd-native-worker'
IMAGES={'native':'localhost/5bsd-r16-native@sha256:ea21dcf744d640ec861110001a00579822eb60b67d04d720bca59068abd99515','linux':'localhost/5bsd-r16-linux@sha256:0acfacc1a5f92e17496c3a820496889f3016a27e60100e4458a4f34f26178406'}
def objects(token,volume_id):
 if not re.fullmatch(r'[a-f0-9]{24}',token): raise ValueError('invalid token')
 try: parsed=uuid.UUID(volume_id)
 except (ValueError,TypeError,AttributeError) as e: raise ValueError('invalid volume ID') from e
 if str(parsed)!=volume_id: raise ValueError('noncanonical volume ID')
 name='csi-cross-'+token; label={'5bsd-lab-storage':name}; meta=lambda n:{'name':n,'labels':label.copy()}
 pv={'apiVersion':'v1','kind':'PersistentVolume','metadata':meta(name),'spec':{'capacity':{'storage':'1Mi'},'accessModes':['ReadWriteOnce'],'persistentVolumeReclaimPolicy':'Retain','storageClassName':'','csi':{'driver':'hostpath.csi.k8s.io','volumeHandle':volume_id},'nodeAffinity':{'required':{'nodeSelectorTerms':[{'matchExpressions':[{'key':'kubernetes.io/hostname','operator':'In','values':[NODE]}]}]}}}}
 pvc={'apiVersion':'v1','kind':'PersistentVolumeClaim','metadata':dict(meta(name),namespace='default'),'spec':{'accessModes':['ReadWriteOnce'],'resources':{'requests':{'storage':'1Mi'}},'storageClassName':'','volumeName':name}}
 value='csi-cross-data-'+token
 def pod(suffix,osname,action):
  command=['/probe',action,'/data/payload']+([value] if action=='write' else [])
  return {'apiVersion':'v1','kind':'Pod','metadata':dict(meta(name+'-'+suffix),namespace='default'),'spec':{'nodeName':NODE,'automountServiceAccountToken':False,'restartPolicy':'Never','activeDeadlineSeconds':900,'containers':[{'name':'probe','image':IMAGES[osname],'imagePullPolicy':'Never','command':command,'volumeMounts':[{'name':'data','mountPath':'/data'}]}],'volumes':[{'name':'data','persistentVolumeClaim':{'claimName':name}}]}}
 return pv,pvc,[pod('native-write','native','write'),pod('linux-read','linux','read'),pod('native-read','native','read')],value
