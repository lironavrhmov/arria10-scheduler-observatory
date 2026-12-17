#!/usr/bin/env python3
"""Post-lock final reporting; no training, tuning, pooled p99, or board access."""
import argparse,bisect,collections,csv,hashlib,json,pathlib,sys
ROOT=pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'round2/scripts'))
import analyze_comparison as comparison
POLICIES={'eevdf','fixed','legacy','linear','dt','gbt'}
MODELS={'legacy','linear','dt','gbt'}
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def shape(entries):
 expected={(m,p,r)for m in ('base','periodic','memory')for p in POLICIES for r in (1,2,3)}
 if len(entries)!=54 or len({e['run_id']for e in entries})!=54 or {(e['mixture'],e['policy'],e['repetition'])for e in entries}!=expected or any(e['split']!='final'for e in entries):raise ValueError('expected54 unique final runs:6 policies x3 mixtures x3 repetitions')
def bounds(phases):
 p=sorted(phases,key=lambda x:int(x['measurement_start_ns']));return p,[int(x['measurement_start_ns'])for x in p]
def choice_count(e,sources,c):
 get=lambda k:int(e.get(k,0));waiting=get('waiting_cpu')>0 and get('waiting_io')>0
 used=bool(get('decision_used'));source=sources.get(str(e.get('decision_id')))
 if used and source is None:raise ValueError('unobserved applied decision source')
 if used and source=='model':c['model_applied']+=1;c['model_applied_both_waiting']+=waiting
 if not waiting or not get('reference_valid'):return
 if source=='model' and get('queue_from_decision') and get('changed_queue'):c['model_queue_used_changed_vs_reference_both_waiting']+=1
 if get('selected_queue')>=0 and get('slice_decision_id') and sources.get(str(e['slice_decision_id']))=='model' and get('changed_slice'):
  c['model_owned_slice_changed_vs_reference_both_waiting']+=1
  c['model_owned_slice_changed_'+('new'if get('fresh_slice')else'retained')+'_both_waiting']+=1

def audit_run(directory,summary):
 sources={};controller=directory/'controller.stdout.jsonl'
 with controller.open()as f:
  for line in f:
   e=json.loads(line)
   if e.get('kind')=='model_decision':sources[str(e['decision_id'])]=e.get('decision_source','unknown')
 phases,starts=bounds(summary['phases']);counts=[collections.Counter()for _ in phases];digest=hashlib.sha256()
 with (directory/'events.jsonl').open('rb')as f:
  for raw in f:
   digest.update(raw)
   if b'"scheduler_choice"'not in raw:continue
   e=json.loads(raw)
   if e.get('kind')!='scheduler_choice':continue
   ts=int(e['ts_ns']);ix=bisect.bisect_right(starts,ts)-1
   if ix>=0 and ts<int(phases[ix]['measurement_end_ns']):choice_count(e,sources,counts[ix])
 result=[]
 for p,c in zip(phases,counts):
  a=p.get('actual_choices',{})
  if c['model_applied']!=a.get('applied_source_model',0)or c['model_applied_both_waiting']!=a.get('applied_when_both_waiting_source_model',0):raise ValueError('raw model application counts disagree with summary')
  result.append({'phase_index':p['phase_index'],'cycle_id':p['cycle_id'],'phase_name':p['phase_name'],**dict(c)})
 return {'run_id':summary['run_id'],'events_sha256':digest.hexdigest(),'controller_sha256':sha(controller),'phases':result}

def range_of(rows,key):
 v=[r.get(key)for r in rows if comparison.finite(r.get(key))];return {'min':min(v),'max':max(v)}if v else None
COUNTS=('model_proposals','controller_backup_proposals','actual_model_applied','actual_controller_backup_applied','actual_model_applied_both_waiting','actual_backup_applied_both_waiting','actual_expired_or_missing_decision_choices','actual_changed_queue_both_waiting','actual_changed_slice_both_waiting')
def aggregate(rows):
 groups=collections.defaultdict(list)
 for r in rows:groups[(r['mixture'],r['policy'])].append(r)
 out=[]
 for (m,p),rs in sorted(groups.items()):
  valid=[r for r in rs if r['comparison_valid']];n20=[r for r in valid if r['udp_wake_tail_comparison_n20']]
  item={'mixture':m,'policy':p,'independent_repetitions':sorted({r['repetition']for r in rs}),'phase_cycle_rows':len(rs),'valid_rows':len(valid),'compute_floor_failures':sum(r['compute_floor_met']is False for r in rs),'zero_wake_rows':sum(r['udp_wake_count']==0 for r in rs),'n20_comparable_rows':len(n20),'n20_lower_wake_and_compute_floor_rows':sum(r['observed_wake_p99_lower']and r['compute_floor_met']for r in n20),'all_phase_compute_floor_met':len(valid)==len(rs)and all(r['compute_floor_met']for r in valid),'compute_ratio_range':range_of(valid,'compute_ratio'),'model_cpu_percent_range':range_of(valid,'model_cpu_percent'),'n20_wake_p99_ratio_range':range_of(n20,'udp_wake_p99_ratio')}
  for k in COUNTS:item[k]=sum(r[k]for r in rs)if all(type(r.get(k))is int for r in rs)else None
  out.append(item)
 return out

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('--manifest',type=pathlib.Path,required=True);p.add_argument('--final-lock',type=pathlib.Path,required=True);p.add_argument('--output',type=pathlib.Path,default=pathlib.Path('round2/evidence/final-capture3'));p.add_argument('--execute-after-final-completion',action='store_true');a=p.parse_args()
 if not a.execute_after_final_completion:p.error('explicit post-final execution required; no final data read')
 lock=json.loads(a.final_lock.read_text());entries=json.loads(a.manifest.read_text());shape(entries)
 result=comparison.compare(entries,ROOT,'final');result.update(manifest_sha256=sha(a.manifest),final_lock_sha256=sha(a.final_lock));comparison.write_outputs(result,a.output.with_name(a.output.name+'-comparison'))
 if result['status']!='complete_observed_comparison' or len(result['rows'])!=486:raise ValueError('complete486 matched phase/cycle rows required; diagnostic comparison retained')
 for e in entries:
  rs=[r for r in result['rows']if r['run_id']==e['run_id']]
  if {(r['cycle_id'],r['phase_name'])for r in rs}!={(c,n)for c in (0,1,2)for n in ('sparse','burst','continuous')}:raise ValueError('expected9 phase/cycle rows per final run')
 audit=[]
 for e in entries:
  if e['policy']in MODELS:
   directory=ROOT/e.get('path','round2/runs/'+e['run_id']);audit.append(audit_run(directory,json.loads((directory/'summary.json').read_text())))
 groups=aggregate(result['rows']);fixed={(r['mixture'],r['repetition'],r['phase_index']):r for r in result['rows']if r['policy']=='fixed'};vs_fixed=[]
 for r in result['rows']:
  if r['policy']not in MODELS:continue
  b=fixed[(r['mixture'],r['repetition'],r['phase_index'])];ok=r['udp_wake_count']>=20 and b['udp_wake_count']>=20 and b['udp_wake_p99_ns']is not None and b['udp_wake_p99_ns']>0
  vs_fixed.append({'run_id':r['run_id'],'fixed_run_id':b['run_id'],'mixture':r['mixture'],'policy':r['policy'],'repetition':r['repetition'],'phase_index':r['phase_index'],'phase_name':r['phase_name'],'cycle_id':r['cycle_id'],'udp_wake_count':r['udp_wake_count'],'fixed_udp_wake_count':b['udp_wake_count'],'n20_wake_p99_ratio_vs_fixed':r['udp_wake_p99_ns']/b['udp_wake_p99_ns']if ok else None,'compute_ratio_vs_fixed':r['compute_units_per_s']/b['compute_units_per_s']})
 byid={e['run_id']:e for e in entries}
 for g in groups:
  aa=[v for x in audit if byid[x['run_id']]['mixture']==g['mixture']and byid[x['run_id']]['policy']==g['policy']for v in x['phases']]
  if aa:
   for k in ('model_queue_used_changed_vs_reference_both_waiting','model_owned_slice_changed_vs_reference_both_waiting','model_owned_slice_changed_new_both_waiting','model_owned_slice_changed_retained_both_waiting'):g[k]=sum(v.get(k,0)for v in aa)
 report={'status':'complete_final_observed_report','acceptance_claim_made':False,'manifest_sha256':sha(a.manifest),'final_lock_sha256':sha(a.final_lock),'groups':groups,'model_vs_fixed_rows':vs_fixed,'raw_model_attribution_audit':audit,'notes':result['notes']+['Allsource changed queue/slice counts are distinct from model-only source-attributed counts. Model slice ownership uses slice_decision_id, including retained allocations; queue use uses latest decision_id and queue_from_decision. Reference is a same-state one-step fixed comparison, not a full counterfactual execution.','Counts sum nonoverlapping guarded windows. Multiple applications can share one model proposal; backup proposals and kernel expired/missing defaults are different.','Summary lower-wake counts require N>=20 in each arm; N20 is descriptive and not significance. No pooled p99 or averaged p99.']}
 a.output.with_suffix('.json').write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
 with a.output.with_suffix('.csv').open('w')as f:
  fields=list(dict.fromkeys(k for g in groups for k in g));w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows({k:json.dumps(v)if isinstance(v,(dict,list))else v for k,v in g.items()}for g in groups)
 lines=['# תוצאות הניסוי הסופי','','54 ריצות, שלוש חזרות עצמאיות לכל מדיניות ותערובת. הטווחים מתארים תצפיות; אין איגום או ממוצע של p99.','','| עומס | מדיניות | כשלי סף תפוקה מתוך27 | שיפור p99 עם סף תפוקה / השוואותN20 | שלבים ללא יקיצות | החלטות מודל / גיבוי | יישום מודל כששני התורים ממתינים |','|---|---|---:|---:|---:|---:|---:|']
 for g in groups:lines.append(f"| {g['mixture']} | {g['policy']} | {g['compute_floor_failures']} | {g['n20_lower_wake_and_compute_floor_rows']} / {g['n20_comparable_rows']} | {g['zero_wake_rows']} | {g['model_proposals']} / {g['controller_backup_proposals']} | {g['actual_model_applied_both_waiting']} |")
 lines+=['','אין להסיק הצלחה או מובהקות אוטומטית מהטבלה. JSON/CSV כוללים השוואות פרטניות ל־EEVDF ולכלל הקבוע, עלות מודל, מקור החלטות, ביקורת אירועים ונתוני תפוקה. הקובץ comparison כולל p50/p99/N, זמני עיבוד, מסירות, מועדים וזיכרון לכל שלב.'];a.output.with_suffix('.md').write_text('\n'.join(lines)+'\n')
 print(json.dumps({'status':report['status'],'groups':len(groups),'model_raw_runs_audited':len(audit),'output':str(a.output)}))
if __name__=='__main__':main()
