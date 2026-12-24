import unittest
from recovery_model import State,step
class Recovery(unittest.TestCase):
 def test_exhaustive_interleavings_are_fail_closed(self):
  states={State()}
  for _ in range(12):
   new=set(states)
   for s in states:
    for gen in (0,s.generation,s.generation+1):
     for op in ('begin','create','allocate','delete','retire','release','forget','crash'):
      t=step(s,op,gen)
      if s.lease and t.link:self.assertTrue(t.lease, (s,op,gen,t))
      if t.link or t.lease:self.assertTrue(t.receipt,(s,op,gen,t))
      if gen!=s.generation and op!='begin':self.assertEqual(t,s)
      new.add(t)
   states=new
  self.assertGreater(len(states),10)
 def test_crash_then_cleanup_and_fenced_old_generation(self):
  s=State();s=step(s,'begin',1);s=step(s,'create',1);s=step(s,'allocate',1);s=step(s,'delete',1)
  self.assertEqual(step(s,'release',1),s);self.assertEqual(step(s,'crash',1),s)
  for op in ('retire','release','forget'):s=step(s,op,1)
  s=step(s,'begin',2);s=step(s,'create',2);s=step(s,'allocate',2)
  for op in ('delete','retire','release','forget'):self.assertEqual(step(s,op,1),s)
if __name__=='__main__':unittest.main()
