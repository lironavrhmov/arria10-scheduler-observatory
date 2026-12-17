import collections,unittest
import report_final_capture3 as r
class ReportTests(unittest.TestCase):
 def test_shape(self):
  rows=[dict(run_id=f'{m}-{p}-{n}',mixture=m,policy=p,repetition=n,split='final')for m in ('base','periodic','memory')for p in r.POLICIES for n in (1,2,3)];r.shape(rows)
  with self.assertRaises(ValueError):r.shape(rows[:-1])
 def event(self,**kw):
  e=dict(waiting_cpu=1,waiting_io=1,decision_used=1,decision_id='2',slice_decision_id='2',reference_valid=1,queue_from_decision=1,changed_queue=1,changed_slice=1,selected_queue=1,fresh_slice=1);e.update(kw);return e
 def test_model_queue_and_new_slice(self):
  c=collections.Counter();r.choice_count(self.event(),{'2':'model'},c);self.assertEqual(c['model_applied_both_waiting'],1);self.assertEqual(c['model_queue_used_changed_vs_reference_both_waiting'],1);self.assertEqual(c['model_owned_slice_changed_new_both_waiting'],1)
 def test_retained_model_slice_latest_backup(self):
  c=collections.Counter();r.choice_count(self.event(decision_id='3',fresh_slice=0),{'2':'model','3':'invalid_metrics_backup'},c);self.assertEqual(c['model_applied'],0);self.assertEqual(c['model_queue_used_changed_vs_reference_both_waiting'],0);self.assertEqual(c['model_owned_slice_changed_retained_both_waiting'],1)
 def test_latest_model_not_owning_fixed_slice(self):
  c=collections.Counter();r.choice_count(self.event(slice_decision_id='1'),{'2':'model','1':'fixed'},c);self.assertEqual(c['model_applied_both_waiting'],1);self.assertEqual(c['model_owned_slice_changed_vs_reference_both_waiting'],0)
 def test_unknown_source_rejected(self):
  with self.assertRaises(ValueError):r.choice_count(self.event(),{},collections.Counter())
 def test_no_waiting_no_opportunity(self):
  c=collections.Counter();r.choice_count(self.event(waiting_io=0),{'2':'model'},c);self.assertEqual(c['model_applied'],1);self.assertEqual(c['model_applied_both_waiting'],0)
 def test_missing_wake_no_false_improvement(self):
  x=dict(mixture='base',policy='linear',repetition=1,comparison_valid=True,udp_wake_tail_comparison_n20=False,compute_floor_met=True,udp_wake_count=0,compute_ratio=1.1,udp_wake_p99_ratio=None,model_cpu_percent=.01)
  for k in r.COUNTS:x[k]=0
  x['actual_model_applied']=None
  g=r.aggregate([x])[0];self.assertEqual(g['zero_wake_rows'],1);self.assertEqual(g['n20_lower_wake_and_compute_floor_rows'],0);self.assertIsNone(g['n20_wake_p99_ratio_range']);self.assertIsNone(g['actual_model_applied'])
if __name__=='__main__':unittest.main()
