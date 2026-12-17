#!/usr/bin/env python3
"""Repeated v2 comparisons from compact run summaries; no independent-p99 pooling."""
import argparse,collections,csv,hashlib,json,math,pathlib
ROOT=pathlib.Path(__file__).resolve().parents[2]
MATCH=('profile_sha256','mixture','split','repetition','experiment_cpu','control_cpu','workers','queue_assignment','period_ms','deadline_ms','periodic_work','memory_mb','timing_sample_every','instrumentation','no_choices','warmup','drain','kernel')
METRICS=('udp_wake_count','udp_wake_p50_ns','udp_wake_p99_ns','udp_wake_tail_expected_count','udp_process_sample_count','udp_process_wall_p50_ns','udp_process_wall_p99_ns','udp_process_cpu_p50_ns','udp_process_cpu_p99_ns','backlog_cross_phase_timing_samples','compute_units_per_s','producer_coverage_fraction','udp_received_per_s','udp_seq_drops','periodic_completed','periodic_misses','periodic_miss_fraction','periodic_raw_jobs','periodic_release_to_finish_p99_ns','periodic_wake_to_cpu_count','periodic_wake_to_cpu_p99_ns','periodic_finished_in_guard_count','periodic_finished_carry_in_count','periodic_finished_in_guard_response_p99_ns','periodic_nominal_releases_in_guard','periodic_release_cohort_completed_by_run_end','periodic_release_cohort_unfinished_by_run_end','periodic_release_cohort_observed_misses','periodic_release_cohort_response_p99_ns','logical_memory_bytes_per_s','controller_cpu_percent','model_cpu_percent','inference_count','inference_p50_cpu_ns','inference_p99_cpu_ns','receipt_to_first_observed_applied_use_count','receipt_to_first_observed_applied_use_p50_ns','receipt_to_first_observed_applied_use_p99_ns')
def finite(x):return type(x) in (int,float) and math.isfinite(x)
def sha(data):return hashlib.sha256(data).hexdigest()
def phase_key(p):return (p.get('cycle_id'),p.get('phase_index'),p.get('phase_settings_sha256'))
def artifacts(directory):
 try:
  raw=(directory/'artifacts.json').read_bytes();p=json.loads(raw)
  return {'artifacts_sha256':sha(raw),'deployment_bundle_sha256':p.get('deployment_bundle_sha256'),'source_snapshot_sha256':p.get('source_snapshot_sha256'),'model_headers':[r for m in p.get('build_manifests',[]) for r in m.get('sources',[]) if r.get('path','').startswith('round2/models/')],'controller_artifact':next((r for r in p.get('artifacts',[]) if pathlib.Path(r['path']).name=='controller'),None),'measurement_artifacts':{pathlib.Path(r['path']).name:r['sha256'] for r in p.get('artifacts',[]) if pathlib.Path(r['path']).name in ('workload-v2','collector-v2','trace-v2.bpf.o')}}
 except (OSError,ValueError,KeyError):return None

def compare(entries,project=ROOT,split=None):
 project=pathlib.Path(project);entries=[e for e in entries if split is None or e.get('split')==split];byid={e['run_id']:e for e in entries}
 if len(byid)!=len(entries):raise ValueError('duplicate manifest run ID')
 loaded={};issues=[];rows=[]
 for e in entries:
  directory=project/e.get('path','round2/runs/'+e['run_id'])
  try:
   raw=(directory/'summary.json').read_bytes();s=json.loads(raw);settings_raw=(directory/'settings.json').read_bytes();settings=json.loads(settings_raw)
  except (OSError,ValueError) as exc:issues.append({'run_id':e['run_id'],'reason':'missing/unreadable run evidence','detail':str(exc)});continue
  errors=[]
  if s.get('run_id')!=e['run_id'] or settings.get('run_id')!=e['run_id']:errors.append('run ID mismatch')
  for k in ('policy','split','mixture','repetition','profile_sha256'):
   if e.get(k)!=settings.get(k):errors.append('manifest settings mismatch '+k)
  if e.get('policy')=='fixed' and settings.get('action')!=e.get('action'):errors.append('manifest action mismatch')
  for k in ('policy','split','mixture','repetition','profile_sha256','kernel','instrumentation'):
   if s.get('settings',{}).get(k)!=settings.get(k):errors.append('summary/settings mismatch '+k)
  if not settings.get('locked_settings_sha256') or s.get('matched_settings_sha256')!=settings.get('locked_settings_sha256'):errors.append('summary matched-settings hash mismatch')
  if s.get('status')!='completed' or s.get('integrity',{}).get('valid') is not True:errors.append('incomplete or invalid telemetry')
  if settings.get('instrumentation')!='full' or settings.get('no_choices') is not False:errors.append('full v2 choice measurement required')
  for k in MATCH:
   if k not in settings or settings[k] is None:errors.append('missing matched setting '+k)
  p=artifacts(directory)
  if p is None or len(p['measurement_artifacts'])!=3:errors.append('missing measurement artifact provenance')
  loaded[e['run_id']]={'entry':e,'summary':s,'settings':settings,'provenance':p,'summary_sha256':sha(raw),'settings_sha256':sha(settings_raw),'errors':errors}
  if errors:issues.append({'run_id':e['run_id'],'reason':'run evidence rejected','errors':errors})
 for rid,r in loaded.items():
  e,s,settings=r['entry'],r['summary'],r['settings'];baseline_id=rid if settings.get('policy')=='eevdf' else e.get('baseline_run_id',settings.get('baseline_run_id'));b=loaded.get(baseline_id);pair_errors=list(r['errors'])
  if b is None:pair_errors.append('matched EEVDF baseline unavailable')
  else:
   if b['errors']:pair_errors.append('baseline invalid')
   if b['settings'].get('policy')!='eevdf':pair_errors.append('baseline is not EEVDF')
   for k in MATCH:
    if settings.get(k)!=b['settings'].get(k):pair_errors.append('baseline mismatch '+k)
   if settings.get('locked_settings_sha256')!=b['settings'].get('locked_settings_sha256'):pair_errors.append('baseline matched-settings hash mismatch')
   if r['provenance'] and b['provenance'] and r['provenance']['measurement_artifacts']!=b['provenance']['measurement_artifacts']:pair_errors.append('baseline measurement binary mismatch')
  bp={phase_key(p):p for p in b['summary'].get('phases',[])} if b else {}
  if b and set(bp)!={phase_key(p) for p in s.get('phases',[])}:pair_errors.append('baseline phase/cycle/settings mismatch')
  if pair_errors and not r['errors']:issues.append({'run_id':rid,'reason':'comparison unavailable','errors':pair_errors})
  for p in s.get('phases',[]):
   q=bp.get(phase_key(p));errors=list(pair_errors)
   if p.get('valid') is not True:errors.append('invalid guarded phase')
   if not q or q.get('valid') is not True:errors.append('invalid/missing baseline phase')
   a=p.get('compute_units_per_s');br=q.get('compute_units_per_s') if q else None
   if not finite(a) or not finite(br) or br<=0:errors.append('unavailable paired compute rate')
   valid=not errors;ratio=a/br if valid else None;pn=p.get('udp_wake_count') or 0;bn=(q.get('udp_wake_count') or 0) if q else None;pv=p.get('udp_wake_p99_ns');bv=q.get('udp_wake_p99_ns') if q else None;wake=valid and pn>0 and bn and finite(pv) and finite(bv) and bv>0
   row={k:settings.get(k) for k in ('policy','model','action','mixture','split','repetition','profile_id','profile_sha256','kernel')};row.update(run_id=rid,baseline_run_id=baseline_id,phase_name=p.get('phase_name'),phase_index=p.get('phase_index'),cycle_id=p.get('cycle_id'),phase_settings_sha256=p.get('phase_settings_sha256'),measurement_start_ns=p.get('measurement_start_ns'),measurement_end_ns=p.get('measurement_end_ns'),comparison_valid=valid,comparison_errors=errors,compute_ratio=ratio,compute_floor_met=ratio>=.95 if ratio is not None else None,baseline_compute_units_per_s=br,baseline_udp_wake_count=bn,baseline_udp_wake_p50_ns=q.get('udp_wake_p50_ns') if q else None,baseline_udp_wake_p99_ns=bv,udp_wake_p99_ratio=pv/bv if wake else None,udp_wake_tail_comparison_n20=bool(wake and pn>=20 and bn>=20),observed_wake_p99_lower=bool(wake and pv<bv) if wake else None,summary_sha256=r['summary_sha256'],settings_sha256=r['settings_sha256'],matched_settings_sha256=settings.get('locked_settings_sha256'),provenance=r['provenance'],baseline_provenance=b['provenance'] if b else None)
   row.update({k:p.get(k) for k in METRICS});row['packet_origin_delivery']=p.get('packet_origin_delivery');row['actual_choices']=p.get('actual_choices',{});row['controller_sources']=p.get('controller_sources',{})
   c=row['actual_choices'];d=row['controller_sources'];row.update(model_proposals=d.get('model',0),fixed_proposals=d.get('fixed',0),controller_backup_proposals=d.get('invalid_metrics_backup',0),exploration_proposals=d.get('exploration',0),actual_model_applied=c.get('applied_source_model',0),actual_controller_backup_applied=c.get('applied_source_invalid_metrics_backup',0),actual_fixed_applied=c.get('applied_source_fixed',0),actual_model_applied_both_waiting=c.get('applied_when_both_waiting_source_model',0),actual_backup_applied_both_waiting=c.get('applied_when_both_waiting_source_invalid_metrics_backup',0),actual_expired_or_missing_decision_choices=c.get('expired_or_missing_decision_adaptive_choices'),actual_changed_queue_both_waiting=c.get('changed_queue_when_both_waiting'),actual_changed_slice_both_waiting=c.get('changed_slice_when_both_waiting'))
   row['actual_source_summary_complete']=sum(v for k,v in c.items() if k.startswith('applied_source_'))==c.get('decision_used',0) and not c.get('applied_source_unobserved',0)
   if not row['actual_source_summary_complete']:
    for key in ('actual_model_applied','actual_controller_backup_applied','actual_fixed_applied','actual_model_applied_both_waiting','actual_backup_applied_both_waiting'):row[key]=None
   row['success_criterion_observed']=bool(valid and ratio>=.95 and wake and pv<bv) if valid and wake else None;rows.append(row)
 grouped=collections.defaultdict(list)
 for r in rows:grouped[tuple(r.get(k) for k in ('split','profile_sha256','mixture','policy','action','phase_name'))].append(r)
 groups=[]
 for key,values in sorted(grouped.items(),key=lambda x:str(x[0])):
  group=dict(zip(('split','profile_sha256','mixture','policy','action','phase_name'),key));valid=[r for r in values if r['comparison_valid']];reps=sorted({r['repetition'] for r in valid});group.update(independent_repetition_count=len(reps),repetitions=reps,run_ids=sorted({r['run_id'] for r in values}),phase_cycle_count=len(values),valid_pair_count=len(valid),all_compute_floors_met=all(r['compute_floor_met'] for r in valid) if valid else None,compute_failure_phase_cycle_count=sum(r['compute_floor_met'] is False for r in values),all_pairs_valid=len(valid)==len(values),minimum_three_repetitions_met=len(reps)>=3)
  for name in ('compute_ratio','udp_wake_p99_ns','udp_wake_p99_ratio','udp_wake_count','udp_process_wall_p99_ns','periodic_miss_fraction','model_cpu_percent','actual_model_applied_both_waiting'):
   numbers=[r[name] for r in valid if finite(r.get(name))];group[name+'_range']={'min':min(numbers),'max':max(numbers)} if numbers else None
  group['run_phase_cycle_results']=[{k:r[k] for k in ('run_id','baseline_run_id','repetition','cycle_id','phase_index','comparison_valid','compute_ratio','udp_wake_p99_ns','udp_wake_count','udp_wake_p99_ratio','success_criterion_observed')} for r in values];groups.append(group)
 complete=len(loaded)==len(entries) and bool(rows) and not issues and all(r['comparison_valid'] for r in rows)
 return {'schema_version':2,'status':'complete_observed_comparison' if complete else 'partial_no_acceptance_claim','split_filter':split,'manifest_run_count':len(entries),'loaded_run_count':len(loaded),'rows':rows,'groups':groups,'issues':issues,'acceptance_claim_made':False,'notes':['All ratios use the exact declared EEVDF profile/repetition/task settings/kernel/method and matching phase/cycle. Measurement artifacts must match.','Cross-repetition numbers are observed min/max ranges, never merged or averaged independent-run p99 values; cycles are not independent repetitions.','Raw wake p99 retains N and expected .01*N tail observations. The separate n20 indicator is descriptive, not a confidence or significance claim.','Packet processing wall/CPU excludes socket residence and transit. Delivery deficits include trailing offered packets and are not asserted entirely network loss.','Whole-job response requires release and finish inside a phase; carry-in and unfinished release cohorts are reported separately and can be censored.','Model proposals, fixed/controller backup proposals, applied decisions, stale/missing kernel decisions, and both-waiting applications remain separate.','No statistical significance or model improvement claim is automatically inferred, including from three repetitions.']}
def write_outputs(result,prefix):
 prefix=pathlib.Path(prefix);prefix.parent.mkdir(parents=True,exist_ok=True);prefix.with_suffix('.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n');rows=result['rows'];fields=list(dict.fromkeys(k for r in rows for k in r))
 with prefix.with_suffix('.csv').open('w',newline='') as f:
  writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
  for row in rows:writer.writerow({k:json.dumps(v,sort_keys=True) if isinstance(v,(dict,list)) else v for k,v in row.items()})
 lines=['# Scheduler repeated comparison','',result['status'],'','Each row is one guarded phase/cycle; `—` means unavailable. No independent-run p99 pooling.','','| Run / mixture / phase / cycle | Policy | Compute / EEVDF | Wake p50 / p99 µs / N | Model used / both waiting |','|---|---|---:|---:|---:|']
 for r in rows:
  value=lambda x:'—' if x is None else f'{x:.3f}'
  lines.append(f"| {r['run_id']} / {r['mixture']} / {r['phase_name']} / {r['cycle_id']} | {r['policy']} | {value(r['compute_ratio'])} | {value(r['udp_wake_p50_ns']/1000 if r['udp_wake_p50_ns'] is not None else None)} / {value(r['udp_wake_p99_ns']/1000 if r['udp_wake_p99_ns'] is not None else None)} / {r['udp_wake_count']} | {r['actual_model_applied']} / {r['actual_model_applied_both_waiting']} |")
 lines+=['','## Repetition ranges','','| Mixture / policy / phase | Independent repetitions | Compute ratio range | Wake p99 µs range |','|---|---:|---:|---:|']
 for g in result['groups']:
  def interval(name,scale=1):
   v=g[name+'_range'];return '—' if v is None else f"{v['min']/scale:.3f}–{v['max']/scale:.3f}"
  lines.append(f"| {g['mixture']} / {g['policy']} / {g['phase_name']} | {g['independent_repetition_count']} | {interval('compute_ratio')} | {interval('udp_wake_p99_ns',1000)} |")
 lines+=['','Issues: '+str(len(result['issues']))+'. Full metrics, exact pair errors, hashes and provenance are in JSON/CSV.',''];prefix.with_suffix('.md').write_text('\n'.join(lines))
def main():
 p=argparse.ArgumentParser();p.add_argument('--manifest',type=pathlib.Path,required=True);p.add_argument('--split',choices=['pilot','fit','selection','final','overhead']);p.add_argument('--output',type=pathlib.Path,required=True);p.add_argument('--project',type=pathlib.Path,default=ROOT);a=p.parse_args();raw=a.manifest.read_bytes();entries=json.loads(raw);entries=entries.get('entries',[]) if isinstance(entries,dict) else entries;result=compare(entries,a.project,a.split);result['manifest_sha256']=sha(raw);write_outputs(result,a.output);print(json.dumps({'status':result['status'],'rows':len(result['rows']),'issues':len(result['issues']),'output':str(a.output)}))
if __name__=='__main__':main()
