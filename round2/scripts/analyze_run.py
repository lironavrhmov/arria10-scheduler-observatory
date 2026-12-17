#!/usr/bin/env python3
"""Streaming v2 run/phase analysis. Raw samples are never replaced by averaged p99s."""
import argparse,bisect,collections,hashlib,json,math,pathlib,sys

def q(values,p):return sorted(values)[math.ceil(len(values)*p)-1] if values else None
def i(e,key,default=0):
 try:return int(e[key])
 except (KeyError,ValueError,TypeError):return default
def records(path):
 with path.open() as f:
  for line_no,line in enumerate(f,1):
   try:event=json.loads(line)
   except ValueError:yield {'kind':'parse_error','line':line_no};continue
   yield event

def inside(end,elapsed,lo,hi):return elapsed>0 and lo<=end-elapsed and end<=hi

def analyze(directory):
 directory=pathlib.Path(directory);settings=json.loads((directory/'settings.json').read_text());path=directory/'events.jsonl';markers=[];start=None;run_end=False;errors=[];seq={};gap_count=0;counts=collections.Counter();last_choice={};decision_sources={}
 for e in records(path):
  kind=e.get('kind');counts[kind]+=1
  if kind=='parse_error':errors.append('invalid JSON line '+str(e['line']));continue
  if e.get('v')!=2:errors.append('non-v2 record');continue
  if e.get('run_id')!=settings['run_id']:errors.append('mixed/missing run ID')
  key=e.get('source'),e.get('cpu',-1);n=i(e,'seq',-1)
  if n<0 or (key in seq and n!=seq[key]+1):gap_count+=1
  seq[key]=n
  if kind=='gap':gap_count+=1
  if kind=='model_decision':decision_sources[str(e.get('decision_id'))]=e.get('decision_source','unknown')
  if kind=='run_start':start=e
  if kind=='run_end' and e.get('source')=='collector':run_end=True
  if kind=='phase':markers.append(e)
  if kind=='scheduler_choice':
   cpu=i(e,'cpu');selection=i(e,'selection_id')
   if cpu in last_choice and selection!=last_choice[cpu]+1:gap_count+=1
   last_choice[cpu]=selection
 if not start:errors.append('missing collector run_start')
 if not run_end:errors.append('missing collector run_end')
 if gap_count:errors.append('telemetry sequence/loss gaps')
 markers.sort(key=lambda e:i(e,'ts_ns'));phases=[]
 for number,marker in enumerate(markers):
  if marker.get('phase_name')=='drain':continue
  if number+1>=len(markers):errors.append('phase missing next board marker/drain');continue
  guard=i(marker,'guard_ns');lo=i(marker,'ts_ns')+guard;hi=i(markers[number+1],'ts_ns')-guard
  spec={k:marker.get(k) for k in ('phase_index','cycle_id','phase_name','offered_rate_pps','offered_burst_packets','work_iterations','phase_duration_ns','guard_ns')};digest=hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()
  phases.append({'phase_index':i(marker,'phase_index'),'cycle_id':i(marker,'cycle_id'),'phase_name':marker['phase_name'],'spec':spec,'phase_settings_sha256':digest,'measurement_start_ns':str(lo),'measurement_end_ns':str(hi),'valid':hi>lo,'errors':[],'_wake':[],'_periodic_wake':[],'_wall':[],'_cpu':[],'_response':[],'_periodic_jobs':[],'_periodic_wake_events':[],'_compute':0,'_producer_ns':0,'_packets':0,'_drops':0,'_memory':0,'_periodic_count':0,'_misses':0,'_backlog':0,'_decisions':collections.Counter(),'_choices':collections.Counter(),'_delay':[],'_ctrl_cpu':0,'_infer_cpu':0,'_ctrl_ns':0,'_inference':[],'_raw_periodic_miss':0,'_periodic_finished_response':[],'_periodic_carry_in':0,'_periodic_cohort_response':[],'_periodic_cohort_misses':0})
 bounds=[int(p['measurement_start_ns']) for p in phases]
 def locate(ts):
  index=bisect.bisect_right(bounds,ts)-1
  return phases[index] if index>=0 and ts<int(phases[index]['measurement_end_ns']) else None
 periodic_tid=next((r['tid'] for r in (start or {}).get('registry',[]) if r.get('name')=='periodic'),None)
 for e in records(path):
  ts=i(e,'ts_ns',-1);phase=locate(ts);kind=e.get('kind')
  if kind=='sample' and e.get('window_valid') is not True:
   for candidate in phases:
    if ts>int(candidate['measurement_start_ns']) and ts-i(e,'elapsed_ns')<int(candidate['measurement_end_ns']):candidate['errors'].append('invalid sample window overlaps guarded phase')
  if kind=='periodic_job':
   cohort=locate(i(e,'release_ns'))
   if cohort:
    cohort['_periodic_cohort_response'].append(i(e,'finish_ns')-i(e,'release_ns'));cohort['_periodic_cohort_misses']+=bool(e.get('missed'))
  if not phase:continue
  lo=int(phase['measurement_start_ns']);hi=int(phase['measurement_end_ns'])
  if kind=='udp_wait':phase['_wake'].append(i(e,'wait_ns'))
  elif kind=='task_wait' and i(e,'tid')==periodic_tid:phase['_periodic_wake'].append(i(e,'wait_ns'));phase['_periodic_wake_events'].append((ts,i(e,'wait_ns')))
  elif kind=='udp_processing':
   if int(e['start_ns'])>=lo:phase['_wall'].append(i(e,'wall_ns'));phase['_cpu'].append(i(e,'cpu_ns'));phase['_backlog']+=i(e,'packet_phase_index')!=phase['phase_index']
  elif kind=='periodic_job':
   phase['_periodic_finished_response'].append(i(e,'finish_ns')-i(e,'release_ns'));phase['_periodic_carry_in']+=i(e,'release_ns')<lo
   if i(e,'release_ns')>=lo:
    phase['_response'].append(i(e,'finish_ns')-i(e,'release_ns'));phase['_periodic_jobs'].append((i(e,'release_ns'),i(e,'first_user_ns')));phase['_raw_periodic_miss']+=bool(e.get('missed'))
  elif kind=='sample':
   if e.get('window_valid') is not True and i(e,'ts_ns')-i(e,'elapsed_ns')<hi:phase['errors'].append('invalid sample window')
   end=i(e,'workload_ts_ns');elapsed=i(e,'workload_elapsed_ns')
   if e.get('window_valid') is True and inside(end,elapsed,lo,hi):
    phase['_producer_ns']+=elapsed;phase['_compute']+=i(e,'compute_units');phase['_packets']+=i(e,'udp_packets_delta');phase['_drops']+=i(e,'udp_drops_delta');phase['_memory']+=i(e,'memory_bytes_delta');phase['_periodic_count']+=i(e,'periodic_completed_delta');phase['_misses']+=i(e,'periodic_misses_delta')
  elif kind in ('model_decision','controller_observation'):
   phase['_decisions']['records']+=1;phase['_decisions'][e.get('decision_source','unknown')]+=1
   if kind=='model_decision':phase['_decisions']['accepted' if e.get('kernel_accepted') else 'rejected']+=1
   elapsed=i(e,'controller_interval_ns')
   if inside(ts,elapsed,lo,hi):phase['_ctrl_ns']+=elapsed;phase['_ctrl_cpu']+=i(e,'controller_cpu_ns');phase['_infer_cpu']+=i(e,'model_cpu_ns');phase['_inference'].extend([i(e,'model_cpu_ns')] if i(e,'model_cpu_ns') else [])
  elif kind=='scheduler_choice':
   c=phase['_choices'];c['selections']+=1;both=i(e,'runnable_cpu')>0 and i(e,'runnable_io')>0;waiting=i(e,'waiting_cpu')>0 and i(e,'waiting_io')>0;c['both_runnable']+=both;c['both_waiting']+=waiting;c['decision_used']+=bool(i(e,'decision_used'));c['queue_from_decision']+=bool(i(e,'queue_from_decision'));c['slice_from_decision']+=bool(i(e,'slice_from_decision'));c['changed_queue_when_both_waiting']+=waiting and bool(i(e,'reference_valid')) and bool(i(e,'changed_queue'));c['changed_slice_when_both_waiting']+=waiting and bool(i(e,'reference_valid')) and bool(i(e,'changed_slice'));c['switched']+=bool(i(e,'switched'));c['same_task']+=not bool(i(e,'switched'));c['origin_'+str(i(e,'origin'))]+=1
   c['expired_or_missing_decision_adaptive_choices']+=i(e,'selected_queue',-1)>=0 and bool(i(e,'reason')&(2|4));c['age_override_choices']+=bool(i(e,'reason')&8);c['fair_reserve_choices']+=bool(i(e,'reason')&32)
   if i(e,'decision_used'):
    c['decision_used_when_both_waiting']+=waiting;c['applied_source_'+decision_sources.get(str(e.get('decision_id')),'unobserved')]+=1
    if waiting:c['applied_when_both_waiting_source_'+decision_sources.get(str(e.get('decision_id')),'unobserved')]+=1
   if i(e,'queue_from_decision'):c['queue_use_source_'+decision_sources.get(str(e.get('decision_id')),'unobserved')]+=1
   if i(e,'slice_from_decision'):c['new_slice_use_source_'+decision_sources.get(str(e.get('slice_decision_id')),'unobserved')]+=1
   if not i(e,'fresh_slice') and i(e,'slice_decision_id'):c['retained_slice_source_'+decision_sources.get(str(e.get('slice_decision_id')),'unobserved')]+=1
   if i(e,'first_use') and i(e,'decision_used'):phase['_delay'].append(i(e,'decision_age_ns'))
 for phase in phases:
  ns=phase['_producer_ns'];wall_ns=int(phase['measurement_end_ns'])-int(phase['measurement_start_ns']);wake=phase['_wake'];timings=phase['_wall'];jobs=phase['_periodic_jobs'];wake_events=sorted(phase['_periodic_wake_events']);wake_times=[t for t,w in wake_events];joined=[];consumed=set()
  for release,first_user in sorted(jobs):
   index=bisect.bisect_left(wake_times,release)
   while index<len(wake_times) and index in consumed:index+=1
   if index<len(wake_times) and wake_times[index]<=first_user:joined.append(wake_times[index]-release);consumed.add(index)
  if not ns:phase['errors'].append('no complete producer interval inside guarded phase')
  phase['valid']=phase['valid'] and not phase['errors'] and not errors
  phase.update(periodic_finished_in_guard_count=len(phase['_periodic_finished_response']),periodic_finished_carry_in_count=phase['_periodic_carry_in'],periodic_finished_in_guard_response_p99_ns=q(phase['_periodic_finished_response'],.99),periodic_release_cohort_completed_by_run_end=len(phase['_periodic_cohort_response']),periodic_release_cohort_observed_misses=phase['_periodic_cohort_misses'],periodic_release_cohort_response_p99_ns=q(phase['_periodic_cohort_response'],.99))
  phase.update(udp_wake_count=len(wake),udp_wake_p50_ns=q(wake,.5),udp_wake_p99_ns=q(wake,.99),udp_wake_target_available=bool(wake),udp_wake_tail_expected_count=len(wake)*.01,udp_process_sample_count=len(timings),udp_process_wall_p50_ns=q(timings,.5),udp_process_wall_p99_ns=q(timings,.99),udp_process_cpu_p50_ns=q(phase['_cpu'],.5),udp_process_cpu_p99_ns=q(phase['_cpu'],.99),backlog_cross_phase_timing_samples=phase['_backlog'],compute_units=phase['_compute'],producer_elapsed_ns=str(ns),producer_coverage_fraction=ns/wall_ns if wall_ns>0 else 0,compute_units_per_s=phase['_compute']*1e9/ns if ns else None,udp_received_per_s=phase['_packets']*1e9/ns if ns else None,udp_seq_drops=phase['_drops'],logical_memory_bytes_per_s=phase['_memory']*1e9/ns if ns else None,periodic_completed=phase['_periodic_count'],periodic_misses=phase['_misses'],periodic_miss_fraction=phase['_misses']/phase['_periodic_count'] if phase['_periodic_count'] else None,periodic_raw_jobs=len(jobs),periodic_raw_misses=phase['_raw_periodic_miss'],periodic_release_to_finish_p99_ns=q(phase['_response'],.99),periodic_wake_to_cpu_count=len(phase['_periodic_wake']),periodic_wake_to_cpu_p99_ns=q(phase['_periodic_wake'],.99),periodic_bpf_first_run_joined_count=len(joined),periodic_release_to_first_cpu_p99_ns=q(joined,.99),controller_cpu_percent=100*phase['_ctrl_cpu']/phase['_ctrl_ns'] if phase['_ctrl_ns'] else None,model_cpu_percent=100*phase['_infer_cpu']/phase['_ctrl_ns'] if phase['_ctrl_ns'] else None,inference_count=len(phase['_inference']),inference_p50_cpu_ns=q(phase['_inference'],.5),inference_p99_cpu_ns=q(phase['_inference'],.99),controller_sources=dict(phase['_decisions']),actual_choices=dict(phase['_choices']),receipt_to_first_observed_applied_use_count=len(phase['_delay']),receipt_to_first_observed_applied_use_p50_ns=q(phase['_delay'],.5),receipt_to_first_observed_applied_use_p99_ns=q(phase['_delay'],.99))
  try:
   final_status=json.loads((directory/'workload-final.json').read_text());epoch=int(final_status['start_ns']);step=int(settings['period_ms'])*1000000;lo=int(phase['measurement_start_ns']);hi=min(int(phase['measurement_end_ns']),int(final_status['ts_ns']));first=max(1,(lo-epoch+step-1)//step);last=(hi-1-epoch)//step;due=max(0,last-first+1)
   phase['periodic_nominal_releases_in_guard']=due if periodic_tid else 0;phase['periodic_release_cohort_unfinished_by_run_end']=max(0,due-len(phase['_periodic_cohort_response'])) if periodic_tid else 0
  except (OSError,ValueError,KeyError,TypeError):
   phase['periodic_nominal_releases_in_guard']=None;phase['periodic_release_cohort_unfinished_by_run_end']=None
  for key in list(phase):
   if key.startswith('_'):del phase[key]
  phase['errors']=list(dict.fromkeys(phase['errors']))
 delivery=None
 try:
  final=json.loads((directory/'workload-final.json').read_text());sender=json.loads((directory/'sender.json').read_text());origin={int(item[0]):item[1:] for item in final.get('packet_phase_counts',[])};by_origin=[]
  for offered in sender.get('phases',[]):
   index=int(offered['phase_index']);received,processed=origin.get(index,[0,0]);sent=int(offered['sent']);row={'phase_index':index,'cycle_id':offered['cycle_id'],'phase_name':offered['name'],'sent':sent,'received_by_final_status':received,'processed_by_final_status':processed,'sent_not_received_by_final_status':max(0,sent-received),'received_unfinished_by_final_status':max(0,received-processed)};by_origin.append(row)
   for phase in phases:
    if phase['phase_index']==index:phase['packet_origin_delivery']=row
  delivery={'scope':'exact packet-origin counts over full offered phases, sampled at final board status after drainage; distinct from guarded current-phase producer rates','final_status_ns':str(final.get('ts_ns')),'drain_marker_ns':sender.get('drain_marker_ns'),'observed_post_offer_drain_ns':str(int(final['ts_ns'])-int(sender['drain_marker_ns'])) if sender.get('drain_marker_ns') else None,'last_received_sequence':final.get('last_received_sequence'),'last_processed_sequence':final.get('last_processed_sequence'),'reordered_observations':final.get('udp_reordered'),'socket_drops_observed':final.get('udp_socket_drops'),'phase_counter_overflow':final.get('packet_phase_counter_overflow',0),'phases':by_origin,'note':'Sent but not received is not asserted to be network loss: it can include socket loss, in-flight or unread queued packets. Sequence-gap counters can miss trailing loss; these origin counts include the trailing offered packets.'}
  if final.get('packet_phase_counter_overflow',0):errors.append('exact packet phase counters overflowed')
 except (OSError,ValueError,KeyError,TypeError):pass
 errors=list(dict.fromkeys(errors));return {'schema_version':2,'run_id':settings['run_id'],'status':'completed' if run_end else 'incomplete','integrity':{'valid':not errors and bool(phases) and all(p['valid'] for p in phases),'errors':errors,'gap_count':gap_count},'settings_ref':'settings.json','matched_settings_sha256':settings.get('locked_settings_sha256'),'settings':{key:settings.get(key) for key in ('mixture','profile_id','profile_sha256','locked_settings_sha256','policy','model','action','split','repetition','instrumentation','kernel')},'event_counts':dict(counts),'packet_delivery':delivery,'phases':phases,'notes':['Phase guards use board acknowledged offered-phase markers, not sender-clock substitution.','Packet processing time begins after recvmsg returns; it is not network transit or socket-queue residence latency.','Packet-origin phase and currently offered phase are kept distinct; cross-phase sampled backlog is counted.','Zero wake observations remain unavailable, not zero latency; processing and deadline targets can remain usable.','Producer throughput/deadline count intervals must lie wholly inside phase guards. Raw periodic response and sampled packet timing quantiles use nearest rank.','Actual scheduler-choice reference is a same-state one-step comparison, not an alternate execution history.']}

def main():
 p=argparse.ArgumentParser();p.add_argument('run',type=pathlib.Path);p.add_argument('--output',type=pathlib.Path);a=p.parse_args()
 result=analyze(a.run);out=a.output or a.run/'summary.json';out.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps({'run_id':result['run_id'],'valid':result['integrity']['valid'],'phases':len(result['phases']),'summary':str(out)}));return 0 if result['integrity']['valid'] else 1
if __name__=='__main__':raise SystemExit(main())
