#!/usr/bin/env python3
"""Synthetic temporary selector fixtures, never operational evidence."""
import json,pathlib,tempfile,unittest
import select_fixed as s
class SelectorTest(unittest.TestCase):
 def corpus(self,root,failed=False):
  entries=[]
  for split in('fit','selection'):
   base=split+'_eevdf'
   for action in [None]+list(range(6)):
    rid=base if action is None else split+'_a'+str(action);policy='eevdf'if action is None else'fixed';e={'run_id':rid,'path':rid,'split':split,'mixture':'base','profile_id':split,'profile_sha256':'hash','repetition':1,'policy':policy,'action':action,'baseline_run_id':None if action is None else base};entries.append(e)
    p={'cycle_id':0,'phase_index':0,'phase_settings_sha256':'phasehash','phase_name':'sparse','valid':True,'compute_units_per_s':100 if action is None else(90+action/10 if failed else 98),'compute_units':1000,'producer_elapsed_ns':'10000000000','udp_wake_count':100,'udp_wake_p99_ns':100 if action is None else 10+action,'udp_process_wall_p99_ns':10,'periodic_completed':0,'periodic_misses':0,'udp_seq_drops':0,'udp_received_per_s':100}
    d={'status':'completed','integrity':{'valid':True},'matched_settings_sha256':'same','settings':{k:e[k]for k in('split','mixture','profile_id','profile_sha256','repetition','policy')},'phases':[p]};d['settings']['instrumentation']='full';(root/rid).mkdir();(root/rid/'summary.json').write_text(json.dumps(d))
  entries.append({'run_id':'never_open_final','path':'does-not-exist','split':'final','policy':'fixed'})
  return entries
 def test_selection_and_no_final_open(self):
  with tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).parent)as td:
   root=pathlib.Path(td);out=s.select(self.corpus(root),root)
   self.assertEqual(out['fixed_action_by_mixture'],{'base':0});self.assertEqual(out['legacy_floor_by_mixture'],{'base':95});self.assertEqual(out['final_runs_read'],[])
 def test_no_eligible_explicit(self):
  with tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).parent)as td:
   root=pathlib.Path(td);out=s.select(self.corpus(root,True),root)
   self.assertEqual(out['fixed_action_by_mixture']['base'],5);self.assertEqual(out['mixtures']['base']['selection_status'],'no_eligible_diagnostic_only')
 def test_incomplete_rejected(self):
  with tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).parent)as td:
   root=pathlib.Path(td);entries=self.corpus(root);entries=[e for e in entries if e['run_id']!='selection_a5']
   with self.assertRaises(ValueError):s.select(entries,root)
 def test_relative_tie_and_missing_wake(self):
  a={'action':0,'worst_normalized_wake_p99':1,'periodic_miss_fraction':.2,'packet_drop_fraction':0,'minimum_compute_ratio':.98};b=dict(a,action=1,worst_normalized_wake_p99=1.0000001,periodic_miss_fraction=.1)
  self.assertGreater(s.compare(a,b),0)
  b['worst_normalized_wake_p99']=None;self.assertLess(s.compare(a,b),0)
if __name__=='__main__':unittest.main()
