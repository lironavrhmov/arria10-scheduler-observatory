#!/usr/bin/env python3
"""Analyze real-board raw journals without pooling independent runs' p99s.
No synthetic measurements are generated. Input files are left untouched.
"""
import argparse,collections,json,math,pathlib,statistics,sys
POLICIES=('eevdf','fixed','adaptive')
MATCH_KEYS=('experiment_cpu','control_cpu','workers','udp_rate_pps','udp_burst_packets','udp_payload_bytes','duration_seconds','warmup_seconds','measurement','compute_batch_iterations','kernel')
def quantile(values,q):
    return sorted(values)[max(0,math.ceil(len(values)*q)-1)] if values else None
def integer(e,key,default=None):
    try:return int(e[key])
    except (KeyError,TypeError,ValueError):return default
def numeric(e,key,default=None):
    try:
        v=float(e[key]);return v if math.isfinite(v) else default
    except (KeyError,TypeError,ValueError):return default
def interval_inside(end,elapsed,lo,hi):
    return end is not None and elapsed is not None and elapsed>0 and lo<=end-elapsed and end<=hi

def analyze(path,load_sender=True):
    path=pathlib.Path(path)
    if path.is_dir():path=path/"events.jsonl"
    records=[];errors=[];warnings=[]
    try:
        with path.open() as f:
            for n,line in enumerate(f,1):
                try:
                    e=json.loads(line)
                    if not isinstance(e,dict) or e.get('v')!=1 or not isinstance(e.get('ts_ns'),str) or integer(e,'ts_ns') is None:raise ValueError('invalid v1 timestamp/schema')
                    e['_line']=n;records.append(e)
                except (ValueError,TypeError) as ex:errors.append(f'line {n}: {ex}')
    except OSError as ex:return {'path':str(path),'valid':False,'errors':[str(ex)],'warnings':[]}
    starts=[e for e in records if e.get('kind')=='run_start']
    if len(starts)!=1:return {'path':str(path),'valid':False,'errors':['expected exactly one run_start']+errors,'warnings':[]}
    start=starts[0];policy=start.get('policy');run_id=start.get('run_id')
    calibration=bool(start.get('calibration') or policy=='calibrate')
    result={'path':str(path),'run_id':run_id,'policy':policy,'settings':start.get('settings',{}),'errors':errors,'warnings':warnings}
    if calibration:result['excluded']='calibration'
    if policy not in POLICIES and policy!='calibrate':errors.append('unknown acceptance policy')
    lo=integer(start,'measurement_start_ns');hi=integer(start,'measurement_end_ns')
    if lo is None or hi is None or lo>=hi:errors.append('missing/invalid explicit measurement cutoffs');result.update(valid=False);return result
    result.update(measurement_start_ns=str(lo),measurement_end_ns=str(hi),measurement_duration_s=(hi-lo)/1e9)
    if any(e.get('run_id')!=run_id for e in records):errors.append('mixed run IDs')
    endings=[e for e in records if e.get('kind')=='run_end' and e.get('source')=='collector']
    if len(endings)!=1:errors.append('missing/duplicate collector run_end')
    elif integer(endings[0],'ts_ns',0)<hi:errors.append('collector ended before measurement cutoff')
    last={};gap_records=[]
    for e in records:
        key=(e.get('source'),e.get('cpu',-1));seq=integer(e,'seq')
        if seq is None:errors.append(f'line {e["_line"]}: missing sequence');continue
        if key in last and seq!=last[key]+1:gap_records.append({'line':e['_line'],'reason':'source_sequence','source':key[0],'cpu':key[1],'previous':last[key],'current':seq})
        last[key]=seq
        if e.get('kind')=='gap':gap_records.append({'line':e['_line'],'reason':e.get('reason','gap'),'ts_ns':e['ts_ns'],'count':e.get('count')})
    if gap_records:errors.append('telemetry sequence gaps or explicit loss events exist in run')
    if endings and any(integer(endings[0],k,0)>0 for k in ('lost_events','sequence_missing','window_overflow')):errors.append('nonzero terminal telemetry loss counters')
    result['telemetry_gaps']=gap_records
    udp_tid=integer(start,'udp_tid');waits=[];switches=[];samples=[];decisions=[]
    for e in records:
        ts=integer(e,'ts_ns',-1);kind=e.get('kind')
        if kind=='sample':samples.append(e)
        if kind=='model_decision':decisions.append(e)
        if not lo<=ts<hi:continue
        if kind=='udp_wait':
            w=integer(e,'wait_ns')
            if w is None or w<0:errors.append(f'line {e["_line"]}: invalid UDP wait')
            elif integer(e,'tid')!=udp_tid:errors.append('UDP wait TID differs from metadata')
            else:waits.append(w)
        elif kind=='sched_switch':switches.append(e)
    if not waits:errors.append('no measured UDP wake observations')
    result['udp_wait']={'count':len(waits),'p50_ns':quantile(waits,.5),'p99_ns':quantile(waits,.99),'max_ns':max(waits) if waits else None,'nearest_rank_p99':math.ceil(.99*len(waits)) if waits else None,'empirical_probability_resolution':1/len(waits) if waits else None,'expected_observations_in_upper_one_percent':len(waits)*.01}
    if len(waits)<1000:warnings.append('fewer than1000 UDP wakes: fewer than10 expected observations in upper1%; p99 tail estimate is coarse')
    warnings.append('Wake waits may be temporally correlated; no IID confidence interval or statistical significance claim is made from individual waits')
    full=[]
    for e in samples:
        ts=integer(e,'ts_ns');elapsed=integer(e,'elapsed_ns')
        overlaps=ts is not None and elapsed is not None and ts>lo and ts-elapsed<hi
        if overlaps and e.get('window_valid') is not True:errors.append(f'line {e["_line"]}: invalid telemetry/statistics window overlaps measurement')
        end=integer(e,'workload_ts_ns');duration=integer(e,'workload_elapsed_ns')
        if interval_inside(end,duration,lo,hi):
            units=numeric(e,'compute_units')
            if e.get('window_valid') is not True or units is None or units<0:continue
            full.append((end-duration,end,units,e))
    full.sort();used=[];previous_end=None
    for begin,end,units,e in full:
        if previous_end is not None:
            if begin<previous_end:errors.append('overlapping compute producer intervals');continue
            if begin>previous_end:warnings.append('gap between accepted compute producer intervals')
        used.append((begin,end,units,e));previous_end=end
    duration=sum(end-begin for begin,end,_,_ in used);units=sum(x[2] for x in used)
    if not duration:errors.append('no complete valid compute producer intervals inside measurement cutoffs')
    coverage=duration/(hi-lo)
    if coverage<.8:errors.append('compute interval coverage below80% of requested measurement window')
    result['compute']={'units':units,'measured_ns':str(duration),'units_per_s':units*1e9/duration if duration else None,'complete_intervals':len(used),'coverage_fraction':coverage,'first_interval_start_ns':str(used[0][0]) if used else None,'last_interval_end_ns':str(used[-1][1]) if used else None}
    result['udp_packets_cumulative_max']=max((integer(e,'udp_packets',0) for e in samples),default=0)
    result['udp_drops_cumulative_max']=max((integer(e,'udp_drops',0) for e in samples),default=0)
    if result['udp_drops_cumulative_max']:warnings.append('UDP sequence gaps detected; packet loss can bias scheduler-only latency interpretation')
    overhead=[];inference=[];accepted=0;fallback=collections.Counter();hashes=set()
    inwindow_decisions=[e for e in decisions if lo<=integer(e,'ts_ns',-1)<hi]
    for e in inwindow_decisions:
        if e.get('kernel_accepted') is True:accepted+=1
        else:errors.append(f'line {e["_line"]}: kernel did not acknowledge requested decision')
        if e.get('fallback_reason','none')!='none':fallback[e['fallback_reason']]+=1
        if e.get('model_hash'):hashes.add(e['model_hash'])
        if policy=='adaptive' and e.get('trained') is not True:errors.append('adaptive decision emitted by untrained model')
        t=integer(e,'ts_ns');d=integer(e,'controller_interval_ns');cost=integer(e,'controller_cpu_ns');infer=integer(e,'model_cpu_ns')
        if interval_inside(t,d,lo,hi):
            if cost is None or cost<0 or infer is None or infer<0:errors.append('invalid controller CPU cost')
            else:
                overhead.append((d,cost,infer))
                if infer>0:inference.append(infer)
    if policy in ('fixed','adaptive','calibrate') and not inwindow_decisions:errors.append('missing controller decisions in measurement window')
    if policy=='adaptive' and not inference:errors.append('adaptive run has no actual inference observations inside complete intervals')
    if len(hashes)>1:errors.append('model artifact changed within run')
    override_values=[integer(e,'overrides') for e in inwindow_decisions]
    override_values=[v for v in override_values if v is not None]
    training_counts=collections.Counter(str(integer(e,'action')) for e in records if e.get('kind')=='training_observation' and integer(e,'action') is not None)
    result['calibration']={'is_calibration':calibration,'training_observations_per_action':dict(sorted(training_counts.items())),'training_observations_total':sum(training_counts.values()),'training_count_scope':'all recorded training_observation events; excluded from acceptance comparison'}
    ctrl_duration=sum(e[0] for e in overhead);ctrl_cost=sum(e[1] for e in overhead);model_cost=sum(e[2] for e in overhead)
    clock_cost=[integer(e,'clock_pair_cpu_ns_min') for e in records if e.get('kind')=='controller_start']
    result['controller']={'decisions_in_window':len(inwindow_decisions),'kernel_accepted_decisions':accepted,'complete_cpu_intervals':len(overhead),'interval_ns':str(ctrl_duration),'cpu_ns':str(ctrl_cost),'cpu_percent_of_one_core':100*ctrl_cost/ctrl_duration if ctrl_duration else (0 if policy=='eevdf' else None),'inference_cpu_percent_of_one_core':100*model_cost/ctrl_duration if ctrl_duration else (0 if policy=='eevdf' else None),'inference_count':len(inference),'inference_p50_cpu_ns':quantile(inference,.5),'inference_p99_cpu_ns':quantile(inference,.99),'clock_pair_cpu_ns_min':min((c for c in clock_cost if c is not None),default=None),'fallback_decisions':dict(fallback),'model_hashes':sorted(hashes),'override_counter_start':override_values[0] if override_values else None,'override_counter_end':override_values[-1] if override_values else None,'override_counter_delta':override_values[-1]-override_values[0] if override_values else None,'override_scope':'between first and last controller decisions inside measurement cutoffs'}
    timeline=sorted((e for e in records if e.get('kind')=='sched_switch' and integer(e,'cpu')==result['settings'].get('experiment_cpu')),key=lambda e:integer(e,'ts_ns',0))
    runtime=collections.Counter();observed=[];covered=0;tids=set(start.get('cpu_tids',[]));tids.add(udp_tid)
    for i,e in enumerate(timeline):
        begin=integer(e,'ts_ns');end=integer(timeline[i+1],'ts_ns') if i+1<len(timeline) else hi
        l=max(lo,begin);r=min(hi,end)
        if r<=l:continue
        tid=integer(e,'next_tid');runtime[str(tid)]+=r-l;covered+=r-l
        if tid in tids and lo<=begin and end<=hi:observed.append(end-begin)
    result['timeline']={'switches_in_window':len(switches),'coverage_fraction':covered/(hi-lo),'runtime_ns_by_tid':{k:str(v) for k,v in sorted(runtime.items())},'experiment_tids':sorted(t for t in tids if t is not None),'observed_experiment_dispatch_intervals':len(observed),'observed_dispatch_p50_ns':quantile(observed,.5),'observed_dispatch_p99_ns':quantile(observed,.99),'note':'Actual dispatch intervals include blocking and higher-priority preemption; these are not requested quantum lengths.'}
    if covered/(hi-lo)<.99:errors.append('actual-switch timeline covers less than99% of measurement window')
    sender_path=path.parent/'sender.json' if path.name=='events.jsonl' else path.with_suffix('.sender.json')
    if load_sender:
        try:
            sender=json.loads(sender_path.read_text());result['sender']=sender
            if sender.get('errors',0):errors.append('external UDP sender reported send errors')
            if sender.get('late_bursts',0):warnings.append('external UDP sender missed burst deadlines; inspect lateness and matched load')
            for sk,mk in [('rate','udp_rate_pps'),('burst','udp_burst_packets'),('bytes','udp_payload_bytes')]:
                if sender.get(sk)!=result['settings'].get(mk):errors.append('sender configuration differs from recorded settings: '+sk)
        except (OSError,ValueError,TypeError):errors.append('missing or invalid sender completion report')
    missing=[k for k in MATCH_KEYS if k not in result['settings']]
    if missing:errors.append('missing matched settings: '+','.join(missing))
    if result['settings'].get('warmup_seconds',0)<1:warnings.append('warmup below1s; sender starts asynchronously after workload gate')
    result['errors']=list(dict.fromkeys(errors));result['warnings']=list(dict.fromkeys(warnings));result['valid']=not result['errors'];return result

def comparison(runs):
    included=[r for r in runs if not r.get('excluded')]
    signatures={json.dumps({k:r.get('settings',{}).get(k) for k in MATCH_KEYS},sort_keys=True) for r in included}
    matched=len(signatures)==1 and bool(included)
    groups={p:[r for r in included if r.get('policy')==p] for p in POLICIES}
    validgroups={p:[r for r in groups[p] if r.get('valid')] for p in POLICIES}
    summary={}
    for p in POLICIES:
        rates=[r['compute']['units_per_s'] for r in validgroups[p]];tails=[r['udp_wait']['p99_ns'] for r in validgroups[p]]
        summary[p]={'runs':len(groups[p]),'valid_runs':len(validgroups[p]),'invalid_run_ids':[r.get('run_id') for r in groups[p] if not r.get('valid')],'per_run_p99_ns':tails,'median_per_run_p99_ns':statistics.median(tails) if tails else None,'p99_range_ns':[min(tails),max(tails)] if tails else None,'per_run_compute_units_per_s':rates,'median_compute_units_per_s':statistics.median(rates) if rates else None}
    base=summary['eevdf'];baseline_rate=base['median_compute_units_per_s'];baseline_p99=base['median_per_run_p99_ns'];floor=.95*baseline_rate if baseline_rate is not None else None
    for p in POLICIES:
        s=summary[p];s['compute_floor_pass_all_valid_runs']=all(v>=floor for v in s['per_run_compute_units_per_s']) if floor is not None and s['valid_runs'] else None
        s['p99_delta_vs_eevdf_ns']=s['median_per_run_p99_ns']-baseline_p99 if baseline_p99 is not None and s['median_per_run_p99_ns'] is not None else None
        s['p99_reduction_vs_eevdf_percent']=100*(baseline_p99-s['median_per_run_p99_ns'])/baseline_p99 if baseline_p99 and s['median_per_run_p99_ns'] is not None else None
        for r in groups[p]:r['comparison_to_eevdf_reference']={'baseline_compute_units_per_s':baseline_rate,'compute_floor_units_per_s':floor,'compute_floor_pass':r.get('compute',{}).get('units_per_s',-1)>=floor if floor is not None and r.get('valid') else None}
    fixed=summary['fixed']['median_per_run_p99_ns'];adaptive=summary['adaptive']['median_per_run_p99_ns']
    complete=all(summary[p]['valid_runs'] and summary[p]['valid_runs']==summary[p]['runs'] for p in POLICIES)
    observed=bool(matched and complete and baseline_p99 is not None and adaptive is not None and adaptive<baseline_p99 and summary['adaptive']['compute_floor_pass_all_valid_runs'])
    return {'settings_matched':matched,'all_three_modes_complete_and_valid':bool(complete),'baseline_reference':'Median of valid independent EEVDF per-run compute rates and p99s; no pooling of waits across repetitions.','compute_floor_fraction':.95,'compute_floor_units_per_s':floor,'policies':summary,'fixed_vs_eevdf_p99_delta_ns':fixed-baseline_p99 if fixed is not None and baseline_p99 is not None else None,'adaptive_vs_fixed_p99_delta_ns':adaptive-fixed if adaptive is not None and fixed is not None else None,'observed_adaptive_success':observed,'statistical_significance_claim':False,'limitations':['Per-run p99 values are kept separate; summary is their median and range.','Small repetition counts cannot establish repeatability or statistical significance.','Scheduler wake-to-run latency excludes network transit and time while UDP receiver is already runnable.']}

def render(report):
    c=report['comparison'];lines=['Measured acceptance comparison (board evidence only)',f"Matched settings: {c['settings_matched']}; all three modes valid: {c['all_three_modes_complete_and_valid']}",f"Compute floor: {c['compute_floor_units_per_s']} units/s (95% of median valid EEVDF run rate)",'','Policy | valid/all runs | median per-run UDP p99 (us) | median compute units/s | floor pass']
    for p in POLICIES:
        s=c['policies'][p];tail=s['median_per_run_p99_ns'];lines.append(f"{p} | {s['valid_runs']}/{s['runs']} | {tail/1000 if tail is not None else 'unavailable'} | {s['median_compute_units_per_s']} | {s['compute_floor_pass_all_valid_runs']}")
    lines+=['',f"Fixed minus EEVDF p99: {c['fixed_vs_eevdf_p99_delta_ns']} ns",f"Adaptive minus fixed p99: {c['adaptive_vs_fixed_p99_delta_ns']} ns",f"Observed adaptive success: {c['observed_adaptive_success']} (no statistical significance claim)",'']
    for r in report['runs']:
        if r.get('excluded'):lines.append(f"{r.get('run_id')}: excluded {r['excluded']}");continue
        lines.append(f"Run {r.get('run_id',r['path'])}: {'VALID' if r.get('valid') else 'INVALID'}")
        for error in r.get('errors',[]):lines.append('  ERROR: '+error)
        for warning in r.get('warnings',[]):lines.append('  Note: '+warning)
        if 'controller' in r:
            x=r['controller'];lines.append(f"  Model inference n={x['inference_count']}, p50={x['inference_p50_cpu_ns']} ns, p99={x['inference_p99_cpu_ns']} ns; controller CPU={x['cpu_percent_of_one_core']}% of one core")
    return '\n'.join(lines)+'\n'

def expand_paths(paths):
    files=[]
    for path in paths:
        path=pathlib.Path(path)
        if not path.is_dir():files.append(path);continue
        if (path/'events.jsonl').exists():files.append(path/'events.jsonl');continue
        canonical=sorted(path.glob('*/events.jsonl'))
        canonical_ids={x.parent.name for x in canonical}
        files.extend(canonical)
        files.extend(x for x in sorted(path.glob('*.jsonl')) if x.stem not in canonical_ids)
    unique=[];seen=set()
    for path in files:
        resolved=path.resolve()
        if resolved not in seen:seen.add(resolved);unique.append(path)
    return unique

def main():
    p=argparse.ArgumentParser();p.add_argument('paths',nargs='+',type=pathlib.Path);p.add_argument('--output',type=pathlib.Path,required=True,help='Output prefix: writes .json and .txt');p.add_argument('--no-sender-report',action='store_true',help='For explicitly labeled test fixtures only')
    a=p.parse_args();files=expand_paths(a.paths)
    runs=[analyze(path,not a.no_sender_report) for path in files];report={'schema_version':1,'runs':runs,'comparison':comparison(runs),'source_files':[str(p) for p in files],'fixture_mode':a.no_sender_report}
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.with_suffix('.json').write_text(json.dumps(report,indent=2)+'\n');text=render(report);a.output.with_suffix('.txt').write_text(text);print(text,end='')
    return 0 if report['comparison']['all_three_modes_complete_and_valid'] and report['comparison']['settings_matched'] else 1
if __name__=='__main__':raise SystemExit(main())
