import unittest
from manifests import objects,IMAGES,NODE
class Manifests(unittest.TestCase):
 def test_binding_and_sequence(self):
  pv,pvc,pods,value=objects('a'*24,'351d66bb-eed5-11f1-8b90-525400550301')
  self.assertEqual(pv['spec']['csi']['volumeHandle'],'351d66bb-eed5-11f1-8b90-525400550301')
  self.assertEqual(pv['spec']['persistentVolumeReclaimPolicy'],'Retain')
  self.assertEqual(pvc['spec']['volumeName'],pv['metadata']['name'])
  self.assertEqual([p['spec']['containers'][0]['image'] for p in pods],[IMAGES['native'],IMAGES['linux'],IMAGES['native']])
  for p in pods:
   self.assertEqual(p['spec']['nodeName'],NODE)
   self.assertEqual(p['spec']['volumes'][0]['persistentVolumeClaim']['claimName'],pv['metadata']['name'])
   self.assertEqual(p['spec']['containers'][0]['imagePullPolicy'],'Never')
  self.assertEqual(pods[0]['spec']['containers'][0]['command'][-1],value)
  self.assertEqual(pods[1]['spec']['containers'][0]['command'],['/probe','read','/data/payload'])
 def test_invalid_identity_fails(self):
  for token,volume in [('a'*23,'351d66bb-eed5-11f1-8b90-525400550301'),('a'*24,'../x'),('a'*24,'351D66BB-EED5-11F1-8B90-525400550301')]:
   with self.assertRaises(ValueError): objects(token,volume)
 def test_distinct_run_names(self):
  a=objects('a'*24,'351d66bb-eed5-11f1-8b90-525400550301');b=objects('b'*24,'351d66bb-eed5-11f1-8b90-525400550301')
  self.assertNotEqual(a[0]['metadata']['name'],b[0]['metadata']['name']);self.assertNotEqual(a[3],b[3])
if __name__=='__main__': unittest.main()
