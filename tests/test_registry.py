import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

path=Path(__file__).resolve().parents[1]/'roles/syncthing/files/registry.py'
spec=importlib.util.spec_from_file_location('registry',path)
r=importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
A='-'.join(['AAAAAAA']*8)
B='-'.join(['BBBBBBB']*8)
C='-'.join(['CCCCCCC']*8)

class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.a={'name':'a','type':'local','path':str(self.root/'a')}
        self.b={'name':'b','type':'local','path':str(self.root/'b')}
    def cfg(self, backends, live=None, **kw):
        return dict(backends=backends, live=live or {}, allowed=['server1','server3','server2'], **kw)
    def test_seed_offline_restore_and_repair(self):
        r.main(self.cfg([self.a,self.b],{'server1':A,'server3':B}))
        r.main(self.cfg([self.a],{'server1':A,'server2':C}))
        out=r.main(self.cfg([self.a,self.b],{'server1':A}))
        self.assertEqual(out['ids'],{'server1':A,'server3':B,'server2':C})
        self.assertEqual(r.read_dir(self.a['path']),r.read_dir(self.b['path']))
        self.assertFalse(r.main(self.cfg([self.a,self.b],{'server1':A}))['changed'])
    def test_tombstone_repair_and_explicit_restore(self):
        r.main(self.cfg([self.a,self.b],{'server1':A,'server2':B}))
        r.main(self.cfg([self.a],remove=['server2'],manage_only=True))
        self.assertNotIn('server2',r.main(self.cfg([self.a,self.b]))['ids'])
        with self.assertRaisesRegex(ValueError,'explicitly restore'):
            r.main(self.cfg([self.a,self.b],{'server2':B}))
        self.assertEqual(r.main(self.cfg([self.a,self.b],{'server2':B},restore=['server2']))['ids']['server2'],B)
    def test_approved_identity_change_causal_order(self):
        r.main(self.cfg([self.a,self.b],{'server1':A}))
        with self.assertRaisesRegex(ValueError,'differs'):
            r.main(self.cfg([self.a],{'server1':B}))
        r.main(self.cfg([self.a],{'server1':B},approve=['server1']))
        self.assertEqual(r.main(self.cfg([self.a,self.b]))['ids']['server1'],B)
    def test_concurrent_conflict(self):
        r.main(self.cfg([self.a],{'server1':A}))
        r.main(self.cfg([self.b],{'server1':B}))
        with self.assertRaisesRegex(ValueError,'conflict'):
            r.main(self.cfg([self.a,self.b]))
        self.assertEqual(r.main(self.cfg([self.a,self.b],{'server1':A},approve=['server1']))['ids']['server1'],A)
    def test_concurrent_delete_and_change(self):
        r.main(self.cfg([self.a,self.b],{'server1':A}))
        r.main(self.cfg([self.a],remove=['server1'],manage_only=True))
        r.main(self.cfg([self.b],{'server1':B},approve=['server1']))
        with self.assertRaisesRegex(ValueError,'conflict'):
            r.main(self.cfg([self.a,self.b],{'server1':B},approve=['server1']))
        self.assertEqual(r.main(self.cfg([self.a,self.b],{'server1':B},approve=['server1'],restore=['server1']))['ids']['server1'],B)
    def test_independent_additions(self):
        r.main(self.cfg([self.a],{'server1':A}))
        r.main(self.cfg([self.b],{'server3':B}))
        self.assertEqual(r.main(self.cfg([self.a,self.b]))['ids'],{'server1':A,'server3':B})
    def test_duplicate_ids(self):
        with self.assertRaisesRegex(ValueError,'duplicate'):
            r.main(self.cfg([self.a],{'server1':A,'server3':A}))
    def test_optional_outage(self):
        r.main(self.cfg([self.a],{'server1':A}))
        original=r.Backend.transfer
        def transfer(backend, events=None):
            if backend.c['name']=='b': raise TimeoutError()
            return original(backend,events)
        with patch.object(r.Backend,'transfer',transfer):
            result=r.main(self.cfg([self.a,self.b],{'server3':B}))
            self.assertEqual(result['ids'],{'server1':A,'server3':B})
            self.assertTrue(result['warnings'])
            with self.assertRaisesRegex(ValueError,'required backend'):
                r.main(self.cfg([self.a,{**self.b,'required':True}]))
    def test_reset_and_prune(self):
        r.main(self.cfg([self.a,self.b],{'server1':A,'server3':B}))
        r.main(dict(backends=[self.a],live={},allowed=['server1'],prune=True))
        self.assertEqual(r.main(self.cfg([self.a,self.b]))['ids'],{'server1':A})
        r.main(self.cfg([self.a,self.b],reset=True,manage_only=True))
        self.assertEqual(r.main(self.cfg([self.a,self.b]))['ids'],{})
    def test_read_only(self):
        r.main(self.cfg([self.a],{'server1':A}))
        ro={**self.a,'read_only':True}
        self.assertEqual(r.main(self.cfg([ro]))['ids'],{'server1':A})
        with self.assertRaisesRegex(ValueError,'no writable'):
            r.main(self.cfg([ro],{'server3':B}))
    def test_git_real_local_repo(self):
        repo=self.root/'repo'; work=self.root/'work'
        subprocess.run(['git','init','--bare','-q',str(repo)],check=True)
        subprocess.run(['git','clone','-q',str(repo),str(work)],check=True,capture_output=True)
        subprocess.run(['git','-C',str(work),'checkout','-qb','main'],check=True)
        (work/'README').write_text('test')
        subprocess.run(['git','-C',str(work),'add','README'],check=True)
        subprocess.run(['git','-C',str(work),'-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','init'],check=True)
        subprocess.run(['git','-C',str(work),'push','-q','origin','main'],check=True)
        git={'name':'git','type':'git','repository':str(repo),'branch':'main','required':True}
        r.main(self.cfg([self.a,git],{'server1':A}))
        self.assertEqual(r.main(self.cfg([self.b,git]))['ids'],{'server1':A})
        r.main(self.cfg([self.a,git],remove=['server1'],manage_only=True))
        self.assertEqual(r.main(self.cfg([self.b,git]))['ids'],{})
    def test_ssh_helper_local_process(self):
        p=self.root/'remote'
        e={}; r.append(e,'server1',A,[])
        out=r.run(['python3','-c',r.SSH_CODE,str(p)],r.encode(e))
        self.assertEqual(r.json.loads(out),e)
        self.assertEqual(r.json.loads(r.run(['python3','-c',r.SSH_CODE,str(p)],'{}')),e)
    def test_corruption_refused(self):
        r.main(self.cfg([self.a],{'server1':A}))
        f=next(Path(self.a['path']).glob('*.json')); f.write_text('{}')
        with self.assertRaisesRegex(ValueError,'digest'):
            r.main(self.cfg([self.a]))

if __name__=='__main__': unittest.main(verbosity=2)
