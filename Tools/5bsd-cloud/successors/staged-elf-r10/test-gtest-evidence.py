import copy
import json
from pathlib import Path
import tempfile
import unittest
import gtest_build_evidence as g

class Evidence(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.log=Path(self.tmp.name)/'log'
        self.compile='c++ -g0 -MF.depend.example.a.pieo -MTa.pieo -c /usr/src/contrib/googletest/test/a.cc -o a.pieo'
        self.link='c++ -g0 -o example a.pieo'
    def collect(self, text, review=None):
        self.log.write_text(text)
        return g.collect(self.log,g.digest(text.encode()),['example'],review)
    def test_complete_object_coverage(self):
        self.assertEqual(len(self.collect(self.compile+'\n'+self.link+'\n')['example']['compile']),1)
        with self.assertRaisesRegex(ValueError,'coverage'):
            self.collect(self.compile+'\n'+self.link+' b.pieo\n')
    def test_late_override(self):
        with self.assertRaisesRegex(ValueError,'debug'):
            self.collect(self.compile+' -g\n'+self.link+'\n')
    def test_indirect_flags(self):
        with self.assertRaisesRegex(ValueError,'indirect'):
            self.collect(self.compile+' @flags\n'+self.link+'\n')
    def fixture(self):
        cut=self.compile.index('-MT')+2
        head=self.compile[:cut]+'--- all_subdir_other ---\n'
        tail=self.compile[cut:]+'\n'
        raw=head+'unrelated command\n'+tail
        text=raw+self.link+'\n'
        row=dict(first=1,last=3,prefix_bytes=cut,program='example',raw_sha256=g.digest(raw.encode()),command=self.compile,command_sha256=g.digest(self.compile.encode()))
        review=dict(log=str(self.log),log_sha256=g.digest(text.encode()),entries=[row])
        return text,review
    def test_literal_fragment(self):
        text,review=self.fixture()
        self.assertTrue(self.collect(text,review)['example']['compile'][0]['reconstructed'])
    def test_omitted_override(self):
        text,review=self.fixture()
        text=text.replace(' -o a.pieo\n',' -o a.pieo -g\n')
        review['log_sha256']=g.digest(text.encode())
        with self.assertRaisesRegex(ValueError,'raw span'):
            self.collect(text,review)
    def test_duplicate_fragment(self):
        text,review=self.fixture();review['entries']*=2
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            self.collect(text,review)
    def test_command_tamper(self):
        text,review=self.fixture();review['entries'][0]['command']+=' -g0'
        with self.assertRaisesRegex(ValueError,'command mismatch'):
            self.collect(text,review)
    def test_dependency_mismatch(self):
        with self.assertRaisesRegex(ValueError,'dependency'):
            g.command_record(self.compile.replace('-MTa.pieo','-MTwrong.pieo'),['example'])

if __name__=='__main__':unittest.main()

def fixture_proof(directory, root, programs):
    """Synthetic completed-build lineage for offline verifier tests only."""
    directory=Path(directory);directory.mkdir(exist_ok=True)
    source='/usr/src/contrib/googletest/googletest/test/gtest_main_unittest.cc'
    text=''.join('c++ -g0 -MF.depend.'+p+'.a.pieo -MTa.pieo -c '+source+' -o a.pieo\nc++ -g0 -o '+p+' a.pieo\n' for p in programs)
    log=directory/'frontend.log';log.write_text(text)
    inputs={str(log):g.digest(text.encode())}
    for name in ('src.conf','make.conf','src-env.conf'):
        path=directory/name;path.write_text('');inputs[str(path)]=g.digest(b'')
    world=directory/'result.json';world.write_text(json.dumps(dict(result='RECOVERED_WORLD_COMPLETION_NOT_BOOTED',kind='world',source_stable=True,original_build=str(directory),inputs_sha256=inputs,frontend_log_sha256=inputs[str(log)])))
    review=directory/'review.json';review.write_text(json.dumps(dict(log=str(log),log_sha256=inputs[str(log)],entries=[])))
    evidence=g.build_evidence(world,g.digest(world.read_bytes()),review,g.digest(review.read_bytes()),programs)
    ep=directory/'evidence.json';ep.write_text(json.dumps(evidence))
    raw=directory/'raw-stage.json';raw.write_text(json.dumps(dict(result='STAGED_NOT_AUDITED',world_build=str(directory),world_root=str(root.resolve()))))
    stage=directory/'stage.json';stage.write_text(json.dumps(dict(result='STAGE_WRAPPER_PASS',inputs_sha256={str(world):g.digest(world.read_bytes())},stage_result_path=str(raw),stage_result_sha256=g.digest(raw.read_bytes()))))
    return dict(path=str(ep),sha256=g.digest(ep.read_bytes()),stage_path=str(stage),stage_sha256=g.digest(stage.read_bytes()))
