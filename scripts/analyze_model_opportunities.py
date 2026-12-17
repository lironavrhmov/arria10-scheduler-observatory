#!/usr/bin/env python3
"""Count controller decisions without equating acknowledgement with dispatch."""
import argparse,collections,json,pathlib

def count(rows):
    model=[r for r in rows if r.get('fallback_reason') in ('none','no_predicted_feasible_action')]
    fixed=[r for r in rows if r.get('fallback_reason')=='invalid_or_stale_metrics_fixed']
    unknown=[r for r in rows if r not in model and r not in fixed]
    both=[r for r in rows if r.get('q_cpu',0)>0 and r.get('q_io',0)>0]
    return {'controller_updates':len(rows),'learned_model_updates':len(model),
      'fixed_backup_updates':len(fixed),'unclassified_updates':len(unknown),
      'model_no_predicted_feasible_action':sum(r.get('fallback_reason')=='no_predicted_feasible_action'for r in model),
      'kernel_acknowledgements':sum(r.get('kernel_accepted')is True for r in rows),
      'model_acknowledged_with_both_queues_nonempty_snapshot':sum(r.get('kernel_accepted')is True for r in both if r in model),
      'both_nonempty_snapshot_decision_ids':[r['decision_id']for r in both],
      'queue_snapshots':[{'q_cpu':a,'q_io':b,'count':n}for(a,b),n in sorted(collections.Counter((r.get('q_cpu'),r.get('q_io'))for r in rows).items())],
      'fallback_reasons':dict(collections.Counter(r.get('fallback_reason')for r in rows)),
      'preferred_queue_counts':dict(collections.Counter(str(r.get('preferred_queue'))for r in model))}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('run_directory',type=pathlib.Path);p.add_argument('--output',required=True,type=pathlib.Path);a=p.parse_args()
    meta=None;decisions=[]
    with (a.run_directory/'events.jsonl').open()as f:
        for line in f:
            r=json.loads(line)
            if r['kind']=='run_start':meta=r
            elif r['kind']=='model_decision':decisions.append(r)
    if meta is None:raise ValueError('missing run_start')
    lo,hi=int(meta['measurement_start_ns']),int(meta['measurement_end_ns'])
    window=[r for r in decisions if lo<=int(r['ts_ns'])<hi]
    result={'schema_version':1,'run_id':meta['run_id'],'measurement_interval_ns':[str(lo),str(hi)],
      'measurement_window':count(window),'whole_recorded_run':count(decisions),
      'kernel_dispatches_using_model_with_both_queues_waiting':None,
      'limitations':['q_cpu/q_io are pre-write kernel snapshots and include the running task.',
        'kernel_accepted confirms receipt, not that a particular dispatch used this generation.',
        'No per-dispatch decision generation and both-queue waiting snapshot were recorded; exact applied-opportunity count is not measurable from this trace.',
        'A decision stays active between updates, so the snapshot count is not the number of future selection opportunities.',
        'All in-window model preferences were IO, same as the fixed policy; queue-order changes relative to fixed were not demonstrated.'],
      'raw_evidence_ref':str(a.run_directory/'events.jsonl')}
    for scope in ('measurement_window','whole_recorded_run'):
        c=result[scope];assert c['learned_model_updates']+c['fixed_backup_updates']+c['unclassified_updates']==c['controller_updates']
    a.output.write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
