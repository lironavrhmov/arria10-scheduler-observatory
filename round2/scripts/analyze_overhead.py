#!/usr/bin/env python3
"""Paired full/none measurement cost; none supplies no wake latency evidence."""
import argparse,collections,json,pathlib,statistics
MATCH=('profile_sha256','mixture','policy','action','repetition','period_ms','deadline_ms','periodic_work','memory_mb','warmup','drain','timing_sample_every','kernel')
def analyze(paths,min_repetitions=3):
 groups={};excluded=[]
 for path in map(pathlib.Path,paths):
  try:s=json.loads((path/'summary.json').read_text());settings=json.loads((path/'settings.json').read_text())
  except (OSError,ValueError) as exc:excluded.append({'path':str(path),'reason':str(exc)});continue
  if settings.get('split')!='overhead' or s.get('status')!='completed' or not s.get('integrity',{}).get('valid'):excluded.append({'path':str(path),'reason':'not a valid completed overhead trial'});continue
  mode=settings.get('instrumentation')
  if mode not in ('full','none'):excluded.append({'path':str(path),'reason':'unsupported instrumentation'});continue
  key=tuple(settings.get(k) for k in MATCH)
  if mode in groups.setdefault(key,{}):raise ValueError('duplicate overhead pair '+str(key))
  groups[key][mode]=(s,settings)
 rows=[];unpaired=[]
 for key,pair in groups.items():
  if set(pair)!=set(('full','none')):unpaired.append({'settings':dict(zip(MATCH,key)),'present':list(pair)});continue
  full,fs=pair['full'];none,ns=pair['none'];opposite={(p['phase_index'],p['cycle_id']):p for p in none['phases']}
  for f in full['phases']:
   n=opposite.get((f['phase_index'],f['cycle_id']))
   if not n or not f.get('valid') or not n.get('valid'):continue
   a=f.get('compute_units_per_s');b=n.get('compute_units_per_s')
   row={k:fs.get(k) for k in MATCH};row.update(phase_index=f['phase_index'],cycle_id=f['cycle_id'],phase_name=f['phase_name'],full_run_id=full['run_id'],none_run_id=none['run_id'],full_compute_units_per_s=a,none_compute_units_per_s=b,compute_change_percent=100*(a/b-1) if a is not None and b else None,full_controller_cpu_percent=f.get('controller_cpu_percent'),none_controller_cpu_percent=n.get('controller_cpu_percent'),full_model_cpu_percent=f.get('model_cpu_percent'),none_model_cpu_percent=n.get('model_cpu_percent'))
   fc=row['full_controller_cpu_percent'];nc=row['none_controller_cpu_percent'];row['controller_cpu_percentage_point_change']=fc-nc if fc is not None and nc is not None else None;rows.append(row)
 aggregate=collections.defaultdict(list)
 for row in rows:aggregate[(row['mixture'],row['policy'],row['action'],row['profile_sha256'],row['phase_name'])].append(row)
 summaries=[]
 for key,values in aggregate.items():
  reps=sorted(set(v['repetition'] for v in values));ratios=[v['compute_change_percent'] for v in values if v['compute_change_percent'] is not None];summary=dict(zip(('mixture','policy','action','profile_sha256','phase_name'),key));summary.update(repetitions=reps,independent_repetition_count=len(reps),minimum_repetitions_met=len(reps)>=min_repetitions,paired_phase_cycle_count=len(values),compute_change_percent_median=statistics.median(ratios) if ratios else None,compute_change_percent_min=min(ratios) if ratios else None,compute_change_percent_max=max(ratios) if ratios else None);summaries.append(summary)
 return {'schema_version':1,'kind':'paired_measurement_overhead','minimum_repetitions':min_repetitions,'all_groups_sufficient':bool(summaries) and all(v['minimum_repetitions_met'] for v in summaries) and not unpaired and not excluded,'pairs':rows,'groups':summaries,'unpaired':unpaired,'excluded':excluded,'notes':['Full/none differ in all gated BPF/core-choice/user-timing instrumentation together; this is not isolated BPF overhead.','None provides no wake latency or raw processing timing claim.','Compute percentages compare paired per-phase producer rates; report independent repetition count and range. Multiple cycles are not independent runs.','CPU0 controller/model cost remains measured in both arms; percentages describe one CPU, not system aggregate.']}
def main():
 p=argparse.ArgumentParser();p.add_argument('runs',nargs='+',type=pathlib.Path);p.add_argument('--output',type=pathlib.Path,required=True);p.add_argument('--minimum-repetitions',type=int,default=3);a=p.parse_args();r=analyze(a.runs,a.minimum_repetitions);a.output.write_text(json.dumps(r,indent=2)+'\n');print(json.dumps({'groups':len(r['groups']),'sufficient':r['all_groups_sufficient'],'output':str(a.output)}))
if __name__=='__main__':main()
