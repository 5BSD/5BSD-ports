#!/usr/bin/env python3.12
import copy
import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location('observer',Path(__file__).with_name('observe-control-plane-stability.py'))
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
class StabilityTests(unittest.TestCase):
    def setUp(self):
        self.sample={'api_ready':'ok','guest_time':10,'pod':{'metadata':{'uid':'p1'},'status':{'phase':'Running','conditions':[{'type':'Ready','status':'True'}],'containerStatuses':[{'name':'controller','ready':True,'restartCount':0}]}},'lease':{'spec':{'holderIdentity':'h1','renewTime':'1970-01-01T00:00:09Z','leaseDurationSeconds':15}}}
    def test_advancing_healthy(self):
        previous=module.assess(self.sample)
        self.sample['guest_time']=16;self.sample['lease']['spec']['renewTime']='1970-01-01T00:00:15Z'
        self.assertEqual(module.assess(self.sample,previous)['lease_age_seconds'],1)
    def test_bad_readiness(self):
        for field in ['api','pod','container']:
            s=copy.deepcopy(self.sample)
            if field=='api':s['api_ready']='failed'
            if field=='pod':s['pod']['status']['conditions']=[]
            if field=='container':s['pod']['status']['containerStatuses'][0]['ready']=False
            with self.subTest(field=field), self.assertRaises(ValueError):module.assess(s)
    def test_stale_future_missing_holder(self):
        for field,value in [('renewTime','1970-01-01T00:00:11Z'),('renewTime','1969-12-31T23:59:55Z'),('holderIdentity','')]:
            s=copy.deepcopy(self.sample);s['lease']['spec'][field]=value
            with self.subTest(field=field,value=value), self.assertRaises(ValueError):module.assess(s)
    def test_changed_or_stuck_controller(self):
        previous=module.assess(self.sample)
        for field in ['pod','restart','holder','renewal']:
            s=copy.deepcopy(self.sample);s['guest_time']=11
            if field!='renewal':s['lease']['spec']['renewTime']='1970-01-01T00:00:10Z'
            if field=='pod':s['pod']['metadata']['uid']='p2'
            if field=='restart':s['pod']['status']['containerStatuses'][0]['restartCount']=1
            if field=='holder':s['lease']['spec']['holderIdentity']='h2'
            with self.subTest(field=field), self.assertRaises(ValueError):module.assess(s,previous)
if __name__=='__main__':unittest.main()
