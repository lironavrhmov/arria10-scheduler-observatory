#!/usr/bin/env python3
"""Synthetic strict pairing, missing targets and independent-repetition tests."""
import copy,json,pathlib,sys,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'round2/scripts'))
from analyze_comparison import compare,write_outputs
with tempfile.TemporaryDirectory(prefix='SYNTHETIC_COMPARE_',dir=ROOT/'round2/tests') as name:
 root=pathlib.Path(name);entries=[]
 for rep in range(1,4):
  for policy in ('eevdf','linear'):
   rid=f'SYNTHETIC_{rep}_{policy}';directory=root/rid;directory.mkdir();entry=dict(run_id=rid,path=rid,policy=policy,mixture='periodic',split='final',repetition=rep,profile_sha256='SYNTHETIC_profile',baseline_run_id=f'SYNTHETIC_{rep}_eevdf');entries.append(entry)
   settings=dict(entry,experiment_cpu=1,control_cpu=0,workers=2,queue_assignment={'cpu0':0,'cpu1':0,'udp':1,'periodic':1},period_ms=10,deadline_ms=3,periodic_work=32768,memory_mb=32,timing_sample_every=8,instrumentation='full',no_choices=False,warmup=2,drain=2,kernel='SYNTHETIC_kernel',locked_settings_sha256='SYNTHETIC_settings',action=3,model=policy)
   phases=[]
   for cycle in (0,1):
    for index,phase in enumerate(('sparse','continuous')):
     phases.append(dict(cycle_id=cycle,phase_index=cycle*2+index,phase_name=phase,phase_settings_sha256=f'SYNTHETIC_{cycle}_{phase}',valid=True,compute_units_per_s=100 if policy=='eevdf' else 98,udp_wake_count=100 if phase=='sparse' else 0,udp_wake_p50_ns=1000 if phase=='sparse' else None,udp_wake_p99_ns=(10000+rep if policy=='eevdf' else 5000+rep) if phase=='sparse' else None,udp_wake_tail_expected_count=1 if phase=='sparse' else 0,udp_process_sample_count=100,udp_process_cpu_p99_ns=2000,udp_process_wall_p99_ns=3000,periodic_finished_carry_in_count=3,periodic_release_cohort_unfinished_by_run_end=2,controller_sources={'model':10} if policy=='linear' else {},actual_choices={'decision_used':20,'applied_source_model':20,'applied_when_both_waiting_source_model':11,'changed_queue_when_both_waiting':7} if policy=='linear' else {'decision_used':0}))
   (directory/'settings.json').write_text(json.dumps(settings));(directory/'summary.json').write_text(json.dumps(dict(run_id=rid,status='completed',integrity={'valid':True},settings=settings,matched_settings_sha256=settings['locked_settings_sha256'],phases=phases)))
   (directory/'artifacts.json').write_text(json.dumps(dict(deployment_bundle_sha256='SYNTHETIC_bundle',source_snapshot_sha256='SYNTHETIC_sources',artifacts=[dict(path='SYNTHETIC/'+n,sha256='SYNTHETIC_'+n) for n in ('workload-v2','collector-v2','trace-v2.bpf.o')])))
 result=compare(entries,root);assert result['status']=='complete_observed_comparison' and len(result['rows'])==24
 sparse=next(g for g in result['groups'] if g['policy']=='linear' and g['phase_name']=='sparse');assert sparse['independent_repetition_count']==3 and sparse['phase_cycle_count']==6 and sparse['udp_wake_p99_ns_range']=={'min':5001,'max':5003}
 continuous=next(r for r in result['rows'] if r['policy']=='linear' and r['phase_name']=='continuous');assert continuous['udp_wake_p99_ns'] is None and continuous['udp_wake_p99_ratio'] is None and continuous['success_criterion_observed'] is None and continuous['compute_ratio']==.98;assert continuous['actual_model_applied_both_waiting']==11 and continuous['periodic_finished_carry_in_count']==3
 assert not result['acceptance_claim_made'];assert next(g for g in compare(entries[:2],root)['groups'] if g['policy']=='linear')['independent_repetition_count']==1
 prefix=root/'report';write_outputs(result,prefix);assert all(prefix.with_suffix(s).exists() for s in ('.json','.csv','.md'))
 missing=compare(entries[1:],root);assert missing['status']=='partial_no_acceptance_claim';assert next(r for r in missing['rows'] if r['run_id']=='SYNTHETIC_1_linear')['compute_ratio'] is None
 # Strict method/kernel mismatch blocks ratios despite equal top-level settings hash.
 path=root/'SYNTHETIC_1_linear/settings.json';settings=json.loads(path.read_text());settings['kernel']='SYNTHETIC_other_kernel';path.write_text(json.dumps(settings));bad=compare(entries,root);assert next(r for r in bad['rows'] if r['run_id']=='SYNTHETIC_1_linear')['comparison_valid'] is False
 settings['kernel']='SYNTHETIC_kernel';path.write_text(json.dumps(settings));path=root/'SYNTHETIC_1_linear/artifacts.json';a=json.loads(path.read_text());a['artifacts'][0]['sha256']='SYNTHETIC_different_binary';path.write_text(json.dumps(a));bad=compare(entries,root);assert any('baseline measurement binary mismatch' in r['comparison_errors'] for r in bad['rows'])
 # Split filtering happens before resolving paths; unavailable final evidence is not read for fit.
 assert compare(entries+[dict(run_id='SYNTHETIC_missing_fit',path='MISSING',split='fit')],root,split='final')['loaded_run_count']==6
print('PASS synthetic comparison: strict kernel/artifact pairing, missing baseline, zero-wake null targets, three independent repetitions versus cycles, raw model-use counts, output formats and split isolation.')
