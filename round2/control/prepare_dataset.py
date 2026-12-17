#!/usr/bin/env python3
"""Stream approved fit/selection logs into causal masked-target training rows.

The corpus manifest is explicit. Final runs are ignored without opening their
summaries or raw files. IDs/phase parameters match outcomes offline, never inputs.
"""
import argparse,bisect,collections,hashlib,json,math,pathlib,statistics

LABEL_VERSION='raw_udp_wait_completion_board_ts_v2'

def quantile(values,p=.99):
    if not values:return None
    values=sorted(values);return values[max(0,math.ceil(p*len(values))-1)]

def stamp(e):return int(e.get('ts_ns',e.get('finish_ns',0)))
def finite(v):return isinstance(v,(int,float))and math.isfinite(v)

def read_run(entry):
    path=pathlib.Path(entry['path']);summary=json.loads((path/'summary.json').read_text())
    integrity=summary.get('integrity',{})
    if summary.get('synthetic')or summary.get('demo')or summary.get('status')!='completed' or summary.get('not_training') or summary.get('failure') or integrity.get('valid')is False or integrity.get('errors')or integrity.get('error_count',0)or integrity.get('gap_count',0)or integrity.get('telemetry_gap_count',0):
        raise ValueError(f'{entry["run_id"]}: invalid/not-training run; inspect summary only')
    events=path/'events.jsonl'
    if not events.is_file():raise ValueError(f'{entry["run_id"]}: merged events.jsonl required')
    kept=collections.defaultdict(list);digest=hashlib.sha256()
    desired={'phase','sample','model_decision','controller_observation','udp_processing','periodic_job','udp_wait','run_start','run_end','gap'}
    with events.open('rb')as f:
        for line in f:
            digest.update(line)
            event=json.loads(line)
            if event.get('synthetic')or event.get('demo'):raise ValueError('synthetic/demo source cannot enter operational dataset')
            if event.get('kind')in desired:kept[event['kind']].append(event)
    if kept['gap']:raise ValueError(f'{entry["run_id"]}: raw telemetry gaps disallow training')
    for values in kept.values():values.sort(key=stamp)
    kept['summary_phases']={(int(p['cycle_id']),int(p['phase_index'])):p for p in summary.get('phases',[])}
    kept['features']=sorted(kept['model_decision']+kept['controller_observation'],key=stamp)
    kept['feature_times']=[stamp(e)for e in kept['features']]
    phases=[]
    for i,e in enumerate(kept['phase']):
        if e.get('phase_name')=='drain':continue
        if i+1>=len(kept['phase']):raise ValueError('phase missing next board marker/drain')
        start=stamp(e);end=stamp(kept['phase'][i+1])
        guard=int(e.get('guard_ns',0))
        if end-start<=2*guard:continue
        params={k:e.get(k)for k in ['phase_name','offered_rate_pps','offered_burst_packets','work_iterations','phase_duration_ns','guard_ns']}
        phases.append({'key':(int(e.get('cycle_id',0)),int(e['phase_index'])),'start':start+guard,'end':end-guard,
                       'params_sha256':hashlib.sha256(json.dumps(params,sort_keys=True).encode()).hexdigest(),'event':e})
    kept['phases']=phases;kept['events_sha256']=digest.hexdigest();kept['path']=path
    kept['action_episodes']=action_episodes(kept)if entry['policy']!='eevdf'else[]
    return kept

def action_episodes(run):
    episodes=[]
    for event in sorted(run['model_decision'],key=lambda e:int(e.get('kernel_received_ns',0))):
        if event.get('kernel_accepted')is not True:raise ValueError('unacknowledged control decision in action trial')
        if event.get('decision_source')not in ('fixed','exploration'):raise ValueError('learned/backup actions cannot masquerade as randomized calibration')
        action=event.get('action');received=int(event['kernel_received_ns']);ttl=int(event.get('ttl_ms',500))*1000000
        if type(action)is not int or not 0<=action<6 or received<=0 or ttl<=0 or ttl>1000000000:raise ValueError('invalid acknowledged action interval')
        expiry=received+ttl
        if episodes and received<episodes[-1]['start']:raise ValueError('receipt clock regression')
        if episodes and action==episodes[-1]['action']and event['decision_source']==episodes[-1]['source']and received<=episodes[-1]['end']:
            episodes[-1]['end']=max(episodes[-1]['end'],expiry);episodes[-1]['last_decision_id']=event['decision_id']
        else:
            if episodes:episodes[-1]['end']=min(episodes[-1]['end'],received)
            episodes.append(dict(start=received,end=expiry,action=action,source=event['decision_source'],first_decision_id=event['decision_id'],last_decision_id=event['decision_id']))
    return episodes

def covering_action(run,start,end):
    episodes=run.get('action_episodes',[])
    at=bisect.bisect_right([e['start']for e in episodes],start)-1
    if at<0 or episodes[at]['end']<end:return None
    return episodes[at]

def sample_intervals(e):
    end=int(e['ts_ns']);elapsed=int(e['elapsed_ns']);cend=int(e['workload_ts_ns']);celapsed=int(e['workload_elapsed_ns'])
    return(end-elapsed,end,cend-celapsed,cend)

def contained(sample,phase):
    try:start,end,cstart,cend=sample_intervals(sample)
    except(KeyError,TypeError,ValueError):return False
    return sample.get('window_valid')is True and start>=phase['start']and end<=phase['end']and cstart>=phase['start']and cend<=phase['end']and end>start and cend>cstart

def timings(run,start,end):
    return[e for e in run['udp_processing']if start<=int(e['start_ns'])and int(e.get('finish_ns',stamp(e)))<end]

def periodic(run,start,end):
    return[e for e in run['periodic_job']if start<=int(e.get('release_ns',0))and int(e.get('finish_ns',stamp(e)))<end]

def phase_outcomes(run,phase):
    official=run.get('summary_phases',{}).get(phase['key'])
    if official is not None:
        if not official.get('valid')or not official.get('compute_units_per_s'):return None
        elapsed=int(official['producer_elapsed_ns']);pps=official.get('udp_received_per_s')or 0;packets=pps*elapsed/1e9;drops=official.get('udp_seq_drops',0)
        return {'compute_units_per_s':official['compute_units_per_s'],'compute_covered_ns':elapsed,'wake_p99_ms':official['udp_wake_p99_ns']/1e6 if official.get('udp_wake_p99_ns')is not None else None,'udp_wait_count':official['udp_wake_count'],
                'processing_wall_p99_ms':official['udp_process_wall_p99_ns']/1e6 if official.get('udp_process_wall_p99_ns')is not None else None,'processing_timing_count':official['udp_process_sample_count'],
                'periodic_miss_fraction':official.get('periodic_miss_fraction'),'packet_drop_fraction':drops/(packets+drops)if packets+drops else 0,'received_pps':pps,'drops':drops,'packets':packets,'method':'authoritative_analyze_run_guarded_phase_summary'}
    samples=[e for e in run['sample']if contained(e,phase)]
    elapsed=sum(int(e['workload_elapsed_ns'])for e in samples);units=sum(float(e['compute_units'])for e in samples)
    if not elapsed or units<=0:return None
    waits=[int(e['wait_ns'])for e in run['udp_wait']if phase['start']<=stamp(e)<phase['end']]
    proc=timings(run,phase['start'],phase['end']);jobs=periodic(run,phase['start'],phase['end'])
    packets=sum(float(e.get('udp_packets_delta',0))for e in samples);drops=sum(float(e.get('udp_drops_delta',0))for e in samples)
    return {'compute_units_per_s':units*1e9/elapsed,'compute_covered_ns':elapsed,'wake_p99_ms':quantile(waits)/1e6 if waits else None,'udp_wait_count':len(waits),
            'processing_wall_p99_ms':quantile([int(e['wall_ns'])for e in proc])/1e6 if proc else None,'processing_timing_count':len(proc),
            'periodic_miss_fraction':sum(bool(e['missed'])for e in jobs)/len(jobs)if jobs else None,
            'packet_drop_fraction':drops/(packets+drops)if packets+drops else 0,'received_pps':packets*1e9/elapsed,'drops':drops,'packets':packets}

def dataset_for(entry,run,baseline_entry,baseline,counts):
    baseline_phases={p['key']:p for p in baseline['phases']}
    for phase in run['phases']:
        bphase=baseline_phases.get(phase['key'])
        if not bphase or bphase['params_sha256']!=phase['params_sha256']:
            raise ValueError(f'{entry["run_id"]}: matched EEVDF phase metadata differs')
        bp=baseline.get('phase_metrics',{}).get(bphase['key']) or phase_outcomes(baseline,bphase);actual=phase_outcomes(run,phase)
        if bp is None or actual is None:counts['phase_without_compute_coverage']+=1;continue
        actual['compute_ratio']=actual['compute_units_per_s']/bp['compute_units_per_s']
        for sample in run['sample']:
            if not contained(sample,phase):continue
            start,end,cstart,cend=sample_intervals(sample);first=min(start,cstart)
            episode=covering_action(run,first,max(end,cend))
            if episode is None:counts['action_changed_or_ttl_gap']+=1;continue
            if entry['policy']=='fixed'and episode['action']!=entry['action']:raise ValueError('actual acknowledged action differs from fixed manifest')
            if entry['policy']=='explore'and episode['source']!='exploration':raise ValueError('exploration trial lacks randomized source provenance')
            at=bisect.bisect_right(run['feature_times'],first)-1
            if at<0:counts['no_prior_feature']+=1;continue
            feature=run['features'][at];fts=feature.get('feature_timestamps',{});available=int(fts.get('features_available_ns',stamp(feature)))
            if available>first or not feature.get('metrics_valid')or len(feature.get('features',[]))!=22:counts['invalid_or_future_feature']+=1;continue
            if first-available>1500000000:counts['stale_feature']+=1;continue
            # Every source timestamp must already have been available at snapshot.
            if any(int(v)>available for k,v in fts.items()if k!='features_available_ns'):raise ValueError('future feature source timestamp')
            # Perf records can be drained after their event window. Outcome labels
            # use actual board completion timestamps, never collector arrival bins.
            completed=[e for e in run['udp_wait']if start<=stamp(e)<end]
            waits=[int(e['wait_ns'])for e in completed]
            if any(v<0 for v in waits):raise ValueError('negative raw UDP wait')
            if any(stamp(e)-int(e['wait_ns'])<episode['start']for e in completed):
                # Do not selectively drop long waits and bias the tail. Reject
                # the whole row if a completed wait spans an action epoch.
                counts['wake_spans_action_epoch_entire_window_rejected']+=1;continue
            n=len(waits);wake=quantile(waits)
            if n!=int(sample.get('udp_wait_count',0)):counts['arrival_count_differs_from_raw_completion_count']+=1
            proc=timings(run,start,end);jobs=periodic(run,start,end)
            targets=[float(wake)/1e6 if n else None,float(sample['compute_units_per_s'])/bp['compute_units_per_s'],quantile([int(e['wall_ns'])for e in proc])/1e6 if proc else None,sum(bool(e['missed'])for e in jobs)/len(jobs)if jobs else None]
            masks=[n>0,True,bool(proc),bool(jobs)]
            objective=int(feature.get('objective_head',{'udp_wake_p99':0,'compute_throughput':1,'udp_processing_wall_p99':2,'periodic_miss_fraction':3}.get(feature.get('objective'),0)))
            row={'v':2,'label_version':LABEL_VERSION,'kind':'model_training_row','origin':'actual_board_randomized_exploration'if entry['policy']=='explore'else'actual_board_constant_action','run_id':entry['run_id'],'split':entry['split'],'mixture':entry['mixture'],'profile_id':entry['profile_id'],'repetition':entry['repetition'],'action':episode['action'],'action_interval_start_ns':str(episode['start']),'action_interval_end_ns':str(episode['end']),'action_first_decision_id':episode['first_decision_id'],'action_last_decision_id':episode['last_decision_id'],
                 'cycle_id':phase['key'][0],'phase_index':phase['key'][1],'phase_metadata_sha256':phase['params_sha256'],'baseline_run_id':baseline_entry['run_id'],'window_valid':True,
                 'features':feature['features'],'features_available_ns':str(available),'feature_event_ns':feature['ts_ns'],'feature_timestamps':fts,
                 'udp_window_start_ns':str(start),'udp_window_end_ns':str(end),'compute_window_start_ns':str(cstart),'compute_window_end_ns':str(cend),
                 'targets':targets,'target_mask':masks,'target_weights':[min(1,n/100)if n else 0,1,min(1,len(proc)/30)if proc else 0,min(1,len(jobs)/30)if jobs else 0],
                 'udp_wait_count':n,'collector_arrival_udp_wait_count':sample.get('udp_wait_count'),'wake_completion_window':'udp_start<=raw_event.ts_ns<udp_end; fullwaitactionepochcovered','processing_timing_count':len(proc),'periodic_completed':len(jobs),'objective_head':objective,
                 'baseline_udp_wait_count':bp['udp_wait_count'],'baseline_wake_p99_ms':bp['wake_p99_ms'],'baseline_processing_wall_p99_ms':bp['processing_wall_p99_ms'],'phase_outcomes':actual,
                 'target_methods':['raw_udp_wait_completion_board_ts_exact_nearest_rank','compute_counter_rate_over_matchingEEVDFphase','rawsampled_processing_exact_nearest_rank','rawcompleted_periodicjobs'],
                 'source_events_sha256':run['events_sha256'],'baseline_events_sha256':baseline['events_sha256']}
            counts['rows']+=1;counts['zero_wake_rows_retained']+=not n
            yield row

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--manifest',required=True);p.add_argument('--out',required=True);args=p.parse_args()
    doc=json.loads(pathlib.Path(args.manifest).read_text());entries=doc.get('entries',doc.get('runs',[]))if isinstance(doc,dict)else doc
    allowed=[e for e in entries if e['split']in('fit','selection')];ignored=[e['run_id']for e in entries if e['split']=='final'];by_id={e['run_id']:e for e in allowed};cache={};counts=collections.Counter();sources={}
    output=pathlib.Path(args.out);output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('w')as target:
        for e in allowed:
            if e['policy']=='eevdf':continue
            if e['policy']not in ('fixed','explore')or(e['policy']=='fixed'and e.get('action')not in range(6)):raise ValueError('training corpus requires fixed or randomized exploration action trials only')
            b=by_id[e['baseline_run_id']]
            if b['policy']!='eevdf'or any(e[k]!=b[k]for k in ['split','mixture','profile_id','repetition']):raise ValueError('baseline config/whole-run split mismatch')
            if b['run_id']not in cache:
                cached=read_run(b);cached['phase_metrics']={p['key']:phase_outcomes(cached,p)for p in cached['phases']}
                for kind in ['sample','udp_wait','udp_processing','periodic_job','features','model_decision','controller_observation']:cached[kind]=[]
                cache[b['run_id']]=cached;sources[b['run_id']]=cached['events_sha256']
            run=read_run(e);sources[e['run_id']]=run['events_sha256']
            for row in dataset_for(e,run,b,cache[b['run_id']],counts):target.write(json.dumps(row,separators=(',',':'),allow_nan=False)+'\n')
    summary={'v':2,'label_version':LABEL_VERSION,'status':'assembled','manifest':args.manifest,'manifest_sha256':hashlib.sha256(pathlib.Path(args.manifest).read_bytes()).hexdigest(),'dataset':str(output),'dataset_sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'counts':dict(counts),'source_events_sha256':sources,'final_runs_ignored_without_opening':ignored,'phase_ids_are_metadata_only':True,'target_masks_preserved':True}
    output.with_suffix('.summary.json').write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps({k:v for k,v in summary.items()if k!='source_events_sha256'}))
if __name__=='__main__':main()
