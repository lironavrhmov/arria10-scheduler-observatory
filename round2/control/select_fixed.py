#!/usr/bin/env python3
"""Lock fixed actions/legacy floors using fit+selection only; never open final runs."""
import argparse,functools,hashlib,json,math,pathlib,statistics

def phase_key(p):return (p['cycle_id'],p['phase_index'],p['phase_settings_sha256'])
def finite(v):return type(v)in(int,float)and math.isfinite(v)
def compatible(s,e):
 if s.get('status')!='completed' or s.get('integrity',{}).get('valid')is not True or s.get('not_training'):raise ValueError('invalid/nontraining calibration run '+e['run_id'])
 for k in ('split','mixture','policy','repetition','profile_id'):
  if s['settings'].get(k)!=e.get(k):raise ValueError('summary/manifest mismatch '+e['run_id']+' '+k)
 if s['settings'].get('instrumentation')!='full':raise ValueError('full measurement required')
 if s['settings'].get('profile_sha256')!=e.get('profile_sha256'):raise ValueError('profile hash mismatch')
 if not s['phases'] or any(p.get('valid')is not True or not finite(p.get('compute_units_per_s'))or p['compute_units_per_s']<=0 for p in s['phases']):raise ValueError('invalid phase '+e['run_id'])

def candidate(action,pairs,split):
 rows=[];wake=[];processing=[];jobs=misses=drops=received=0
 for e,s,b in pairs:
  if e['split']!=split or e['action']!=action:continue
  bp={phase_key(p):p for p in b['phases']}
  if set(bp)!={phase_key(p)for p in s['phases']}:raise ValueError('phase mismatch '+e['run_id'])
  for p in s['phases']:
   q=bp[phase_key(p)];ratio=p['compute_units_per_s']/q['compute_units_per_s'];n=p.get('udp_wake_count',0);bn=q.get('udp_wake_count',0)
   cost=p['udp_wake_p99_ns']/q['udp_wake_p99_ns']if n>=20 and bn>=20 and finite(p.get('udp_wake_p99_ns'))and finite(q.get('udp_wake_p99_ns'))and q['udp_wake_p99_ns']>0 else None
   proc=p['udp_process_wall_p99_ns']/q['udp_process_wall_p99_ns']if finite(p.get('udp_process_wall_p99_ns'))and finite(q.get('udp_process_wall_p99_ns'))and q['udp_process_wall_p99_ns']>0 else None
   if cost is not None:wake.append(cost)
   if proc is not None:processing.append(proc)
   jobs+=p.get('periodic_completed',0);misses+=p.get('periodic_misses',0);drops+=p.get('udp_seq_drops',0);received+=p.get('udp_received_per_s',0)*int(p['producer_elapsed_ns'])/1e9
   rows.append({'run_id':e['run_id'],'baseline_run_id':e['baseline_run_id'],'cycle_id':p['cycle_id'],'phase_index':p['phase_index'],'phase_name':p['phase_name'],'compute_ratio':ratio,'udp_wake_count':n,'baseline_udp_wake_count':bn,'normalized_wake_p99':cost,'normalized_processing_wall_p99':proc})
 if not rows:raise ValueError('no '+split+' evidence for action '+str(action))
 ratios=[r['compute_ratio']for r in rows]
 return {'action':action,'split':split,'eligible':min(ratios)>=.95,'minimum_compute_ratio':min(ratios),'compute_failure_phase_count':sum(v<.95 for v in ratios),'worst_normalized_wake_p99':max(wake)if wake else None,'wake_comparable_phase_count':len(wake),'worst_normalized_processing_wall_p99':max(processing)if processing else None,'periodic_miss_fraction':misses/jobs if jobs else None,'packet_drop_fraction':drops/(received+drops)if received+drops else None,'phase_results':rows}

def compare(a,b):
 # Relative epsilon applies to latency only. Other ties follow the frozen order.
 av=a['worst_normalized_wake_p99'];bv=b['worst_normalized_wake_p99']
 if av is None or bv is None:
  if av is not None:return -1
  if bv is not None:return 1
 elif abs(av-bv)>1e-6*max(abs(av),abs(bv),1e-300):return -1 if av<bv else 1
 ak=(a['periodic_miss_fraction']or 0,a['packet_drop_fraction']or 0,-a['minimum_compute_ratio'],a['action']);bk=(b['periodic_miss_fraction']or 0,b['packet_drop_fraction']or 0,-b['minimum_compute_ratio'],b['action'])
 return (ak>bk)-(ak<bk)

def select(entries,project):
 project=pathlib.Path(project);cache={};accepted=[];pairs=[];baselines={}
 # Exclude final entries BEFORE resolving any path or opening any file.
 entries=[e for e in entries if e.get('split')in('fit','selection')and e.get('policy')in('eevdf','fixed')]
 byid={e['run_id']:e for e in entries}
 if len(byid)!=len(entries):raise ValueError('duplicate run IDs')
 def load(e):
  if e['run_id']not in cache:
   p=project/e['path']/'summary.json';s=json.loads(p.read_text());compatible(s,e);cache[e['run_id']]=s;accepted.append({'run_id':e['run_id'],'summary_sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
  return cache[e['run_id']]
 for e in entries:
  s=load(e)
  if e['policy']=='eevdf':baselines[e['run_id']]=(e,s)
  else:
   b=byid.get(e.get('baseline_run_id'))
   if not b or b['policy']!='eevdf' or any(e[k]!=b[k]for k in('split','mixture','profile_id','repetition','profile_sha256')):raise ValueError('independent matched baseline missing '+e['run_id'])
   bs=load(b)
   if s.get('matched_settings_sha256')!=bs.get('matched_settings_sha256'):raise ValueError('matched settings mismatch '+e['run_id'])
   pairs.append((e,s,bs))
 out={'schema_version':2,'status':'locked_from_pre_final_calibration','final_runs_read':[],'criterion':{'selection_split_only':True,'compute_floor_each_phase':.95,'wake_min_n_each_arm':20,'latency_relative_tie_epsilon':1e-6,'order':['eligible in every selection phase/cycle','min worst normalized wake p99','min periodic miss fraction','min packet sequence drop fraction','max minimum compute ratio','lower action id deterministic exact tie'],'missing_wake':'not imputed; processing remains separate','packet_drop_definition':'guarded sequence gaps/(received+sequence gaps), not all offered packet loss','no_eligible':'max minimum measured compute ratio diagnostic, never success','legacy_floor':'.95*median per-run whole-profile guarded EEVDF compute rate from fit+selection'},'fixed_action_by_mixture':{},'legacy_floor_by_mixture':{},'mixtures':{},'source_summaries':accepted}
 for mixture in sorted({e['mixture']for e in entries}):
  mp=[x for x in pairs if x[0]['mixture']==mixture];selection=[candidate(a,mp,'selection')for a in range(6)];fit=[candidate(a,mp,'fit')for a in range(6)]
  # Every selection block must contain all6actions; incomplete data cannot win.
  blocks={}
  for e,_,_ in mp:
   if e['split']=='selection':blocks.setdefault((e['profile_id'],e['repetition']),set()).add(e['action'])
  if not blocks or any(v!=set(range(6))for v in blocks.values()):raise ValueError('incomplete selection action block '+mixture)
  eligible=[c for c in selection if c['eligible']];ranked=sorted(eligible,key=functools.cmp_to_key(compare))
  status='eligible_selected'if ranked else 'no_eligible_diagnostic_only'
  chosen=ranked[0]if ranked else max(selection,key=lambda c:(c['minimum_compute_ratio'],-c['action']))
  if ranked and chosen['worst_normalized_wake_p99']is None:status='no_comparable_wake_diagnostic_only'
  rates=[];ids=[]
  for rid,(e,s)in baselines.items():
   if e['mixture']!=mixture:continue
   elapsed=sum(int(p['producer_elapsed_ns'])for p in s['phases'])/1e9;units=sum(p['compute_units']for p in s['phases'])
   if elapsed<=0 or units<=0:raise ValueError('invalid baseline counters '+rid)
   rates.append(units/elapsed);ids.append(rid)
  floor=.95*statistics.median(rates);out['fixed_action_by_mixture'][mixture]=chosen['action'];out['legacy_floor_by_mixture'][mixture]=floor
  out['mixtures'][mixture]={'selection_status':status,'chosen_action':chosen['action'],'selection_candidates':selection,'fit_candidates_report_only':fit,'legacy_floor':floor,'legacy_baseline_run_ids':ids,'legacy_baseline_profile_rates':rates}
 return out

def main():
 p=argparse.ArgumentParser();p.add_argument('--manifest',type=pathlib.Path,required=True);p.add_argument('--out',type=pathlib.Path,required=True);p.add_argument('--project',type=pathlib.Path,default=pathlib.Path(__file__).resolve().parents[2]);a=p.parse_args();raw=a.manifest.read_bytes();entries=json.loads(raw);out=select(entries.get('entries',[])if isinstance(entries,dict)else entries,a.project);out['manifest_sha256']=hashlib.sha256(raw).hexdigest();a.out.parent.mkdir(parents=True,exist_ok=True);a.out.write_text(json.dumps(out,indent=2,allow_nan=False)+'\n');print(json.dumps({k:out[k]for k in('fixed_action_by_mixture','legacy_floor_by_mixture','final_runs_read')}))
if __name__=='__main__':main()
