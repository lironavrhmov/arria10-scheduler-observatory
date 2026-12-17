#!/usr/bin/env python3
"""Unit fixtures only; no operational dataset/model is written."""
import collections,copy,json,pathlib,tempfile,unittest
import prepare_dataset as d
class DatasetTest(unittest.TestCase):
 def fixture(self):
  phase=dict(key=(0,0),start=1000000000,end=4000000000,params_sha256='fixture-params',event={})
  sample=dict(ts_ns='3000000000',elapsed_ns='1000000000',workload_ts_ns='2900000000',workload_elapsed_ns='1000000000',window_valid=True,compute_units=40,compute_units_per_s=40,udp_wait_count=0,udp_wait_p99_ns=None)
  event=dict(ts_ns='1800000000',features=[1]+[0]*21,metrics_valid=True,objective_head=2,feature_timestamps=dict(features_available_ns='1800000000',stats_udp_end_ns='1700000000'))
  summary=dict(valid=True,compute_units_per_s=40,producer_elapsed_ns='1000000000',udp_wake_p99_ns=None,udp_wake_count=0,udp_process_wall_p99_ns=100000,udp_process_sample_count=1,periodic_miss_fraction=1,udp_received_per_s=1,udp_seq_drops=0)
  run=dict(phases=[phase],sample=[sample],features=[event],feature_times=[1800000000],udp_processing=[dict(start_ns='2100000000',finish_ns='2100100000',ts_ns='2100100000',wall_ns=100000)],periodic_job=[dict(release_ns='2150000000',finish_ns='2160000000',ts_ns='2160000000',missed=True)],udp_wait=[],summary_phases={(0,0):summary},events_sha256='fixture-only',action_episodes=[dict(start=1000000000,end=4000000000,action=3,source='fixed',first_decision_id='1',last_decision_id='2')])
  baseline=dict(phases=[phase],phase_metrics={(0,0):dict(compute_units_per_s=50,wake_p99_ms=None,udp_wait_count=0,processing_wall_p99_ms=.2)},events_sha256='fixture-only-baseline')
  entry=dict(run_id='fixture-fixed',split='fit',mixture='base',profile_id='fixture',repetition=1,action=3,policy='fixed')
  return entry,run,dict(run_id='fixture-eevdf'),baseline
 def test_zero_wake_window_trains_other_heads(self):
  entry,run,b,base=self.fixture();counts=collections.Counter();rows=list(d.dataset_for(entry,run,b,base,counts))
  self.assertEqual(len(rows),1);r=rows[0]
  self.assertEqual(r['target_mask'],[False,True,True,True]);self.assertEqual(r['targets'],[None,.8,.1,1]);self.assertEqual(r['objective_head'],2);self.assertEqual(counts['zero_wake_rows_retained'],1)
 def test_future_features_rejected(self):
  entry,run,b,base=self.fixture();run['features'][0]['feature_timestamps']['features_available_ns']='2000000000';counts=collections.Counter()
  self.assertEqual(list(d.dataset_for(entry,run,b,base,counts)),[]);self.assertEqual(counts['invalid_or_future_feature'],1)
 def test_both_windows_and_full_processing_interval(self):
  _,run,_,_=self.fixture();phase=run['phases'][0];sample=run['sample'][0]
  self.assertTrue(d.contained(sample,phase));sample['workload_elapsed_ns']='2500000000';self.assertFalse(d.contained(sample,phase))
  run['udp_processing'][0]['start_ns']='1900000000';self.assertEqual(d.timings(run,2000000000,3000000000),[])
 def test_synthetic_source_rejected_before_raw(self):
  with tempfile.TemporaryDirectory(prefix='fixture-summary-',dir=pathlib.Path(__file__).parent)as td:
   p=pathlib.Path(td);(p/'summary.json').write_text(json.dumps(dict(status='completed',synthetic=True)))
   with self.assertRaises(ValueError):d.read_run(dict(path=str(p),run_id='fixture'))
 def test_exploration_action_and_ttl_coverage(self):
  entry,run,b,base=self.fixture();entry.update(policy='explore',action=None);run['action_episodes'][0].update(action=4,source='exploration');counts=collections.Counter()
  rows=list(d.dataset_for(entry,run,b,base,counts));self.assertEqual(rows[0]['action'],4);self.assertEqual(rows[0]['origin'],'actual_board_randomized_exploration')
  run['action_episodes'][0]['end']=2500000000;counts=collections.Counter();self.assertEqual(list(d.dataset_for(entry,run,b,base,counts)),[]);self.assertEqual(counts['action_changed_or_ttl_gap'],1)
 def test_receipts_merge_renewals_not_action_changes_or_ttl_gaps(self):
  def event(t,a):return dict(kernel_received_ns=str(t),kernel_accepted=True,decision_source='exploration',action=a,decision_id=str(t),ttl_ms=500)
  run=dict(model_decision=[event(1000000000,3),event(1100000000,3),event(1200000000,3),event(1400000000,4),event(3000000000,4)])
  eps=d.action_episodes(run);self.assertEqual(len(eps),3);self.assertEqual(eps[0]['end'],1400000000);self.assertEqual(eps[1]['end'],1900000000)
  run['action_episodes']=eps;self.assertIsNone(d.covering_action(run,1300000000,1500000000));self.assertIsNone(d.covering_action(run,1800000000,3100000000));self.assertEqual(d.covering_action(run,1100000000,1300000000)['action'],3)
 def test_delayed_arrival_labels_use_board_completion_window_boundaries(self):
  entry,run,b,base=self.fixture();run['sample'][0].update(udp_wait_count=99,udp_wait_p99_ns=9999999)
  # Delayed old record, exactstart, inwindow, exactend, future record.
  run['udp_wait']=[dict(ts_ns=str(t),wait_ns=str(w))for t,w in [(1999999999,900000),(2000000000,100),(2500000000,200),(3000000000,800000),(3100000000,700000)]]
  counts=collections.Counter();rows=list(d.dataset_for(entry,run,b,base,counts));r=rows[0]
  self.assertEqual(r['udp_wait_count'],2);self.assertEqual(r['targets'][0],.0002);self.assertEqual(r['target_weights'][0],.02);self.assertTrue(r['target_mask'][0]);self.assertEqual(r['collector_arrival_udp_wait_count'],99);self.assertEqual(r['label_version'],d.LABEL_VERSION);self.assertEqual(counts['arrival_count_differs_from_raw_completion_count'],1)
 def test_old_arrival_count_does_not_invent_wake_target(self):
  entry,run,b,base=self.fixture();run['sample'][0].update(udp_wait_count=9,udp_wait_p99_ns=999);run['udp_wait']=[dict(ts_ns='1999999999',wait_ns='100')]
  r=list(d.dataset_for(entry,run,b,base,collections.Counter()))[0];self.assertEqual(r['udp_wait_count'],0);self.assertIsNone(r['targets'][0]);self.assertFalse(r['target_mask'][0])
 def test_cross_action_wait_rejects_entire_window_not_only_tail(self):
  entry,run,b,base=self.fixture();run['action_episodes'][0]['start']=1900000000;run['udp_wait']=[dict(ts_ns='2100000000',wait_ns='300000000'),dict(ts_ns='2200000000',wait_ns='100')];counts=collections.Counter()
  self.assertEqual(list(d.dataset_for(entry,run,b,base,counts)),[]);self.assertEqual(counts['wake_spans_action_epoch_entire_window_rejected'],1)
 def test_quantile_exact_nearest_rank(self):
  self.assertEqual(d.quantile([2,9,1],.5),2);self.assertEqual(d.quantile([2,9,1]),9);self.assertIsNone(d.quantile([]))
if __name__=='__main__':unittest.main()
