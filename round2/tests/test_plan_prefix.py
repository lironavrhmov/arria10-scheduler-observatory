#!/usr/bin/env python3
"""Offline campaign namespace safety and unchanged workload-randomization tests."""
import copy,hashlib,importlib.util,json,pathlib,tempfile,unittest
SOURCE=pathlib.Path(__file__).resolve().parents[1]/'scripts/make_plan.py';spec=importlib.util.spec_from_file_location('make_plan',SOURCE);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class PrefixTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).parent);self.addCleanup(self.tmp.cleanup);self.root=pathlib.Path(self.tmp.name);(self.root/'p.json').write_text('{"synthetic_fixture":true}\n');self.config={'seed':42,'repetitions':3,'mixtures':['base','periodic','memory'],'profiles':[{'split':'fit','profile_id':'fixture','path':'p.json','configurations':[{'policy':'eevdf'},{'policy':'fixed','action':3},{'policy':'explore'}]}]}
 def test_default_empty_identical(self):
  old=m.generate(self.config,self.root);empty=m.generate(dict(self.config,run_id_prefix=''),self.root)
  # Exact configuration provenance hashes differ when a key is explicitly added.
  for a,b in zip(old,empty):
   self.assertEqual(a['locked_plan_sha256'],hashlib.sha256(json.dumps(self.config,sort_keys=True,separators=(',',':')).encode()).hexdigest())
   self.assertNotIn('campaign_id',a);a.pop('locked_plan_sha256');b.pop('locked_plan_sha256');self.assertEqual(a,b)
 def test_all_ids_paths_baselines_prefixed_and_order_seed_preserved(self):
  old=m.generate(self.config,self.root);new=m.generate(dict(self.config,run_id_prefix='c2_',campaign_id='capture2'),self.root);self.assertEqual(len(old),len(new));ids={r['run_id']for r in new}
  for before,after in zip(old,new):
   self.assertEqual(after['run_id'],'c2_'+before['run_id']);self.assertEqual(after['path'],'round2/runs/'+after['run_id']);self.assertEqual(after['campaign_id'],'capture2');self.assertEqual(after['plan_seed'],before['plan_seed'])
   if before['baseline_run_id']is None:self.assertIsNone(after['baseline_run_id'])
   else:self.assertEqual(after['baseline_run_id'],'c2_'+before['baseline_run_id']);self.assertIn(after['baseline_run_id'],ids)
   if before['policy']=='explore':self.assertEqual(before['seed'],after['seed'])
 def test_unsafe_prefix_rejected(self):
  for prefix in(None,123,'../','a/b','a.b','-flag','space here','c\n','é','x'*33):
   with self.subTest(prefix=prefix),self.assertRaisesRegex(ValueError,'run_id_prefix'):m.generate(dict(self.config,run_id_prefix=prefix),self.root)
 def test_too_long_combined_id_rejected(self):
  c=copy.deepcopy(self.config);c['profiles'][0]['profile_id']='x'*100
  with self.assertRaisesRegex(ValueError,'exceeds120'):m.generate(dict(c,run_id_prefix='c2_'),self.root)
if __name__=='__main__':unittest.main()
