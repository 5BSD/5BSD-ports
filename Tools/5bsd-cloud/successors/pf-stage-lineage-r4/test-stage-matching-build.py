import importlib.util
from pathlib import Path
import unittest

SCRIPT=Path(__file__).with_name('stage-matching-build.py')
spec=importlib.util.spec_from_file_location('stage_matching_build',SCRIPT)
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)

class Tests(unittest.TestCase):
 def test_native_dtrace_is_pinned_on_both_staging_targets(self):
  base=mod.make_base(Path('/usr/src'),Path('/usr/obj/run'),16)
  self.assertEqual(base[:6],['env','MAKEOBJDIRPREFIX=/usr/obj','make','-C','/usr/src','-j16'])
  self.assertIn('DTRACE=/usr/sbin/dtrace',base)
  self.assertIn('KERNCONF=GENERIC',base)
  self.assertEqual(base[-1],'CAPIMAGE_REQUIRE_SIGNATURES=no')
  self.assertNotIn('DTRACE=dtrace',base)

if __name__=='__main__':unittest.main(verbosity=2)
