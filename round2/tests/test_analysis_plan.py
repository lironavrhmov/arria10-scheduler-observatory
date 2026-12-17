#!/usr/bin/env python3
"""Synthetic v2 correctness fixtures only; no board experiment."""
import contextlib,io,json,pathlib,subprocess,sys,tempfile,unittest.mock
ROOT=pathlib.Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'round2/scripts'))
from analyze_run import analyze
from make_plan import generate
import run_experiment
with tempfile.TemporaryDirectory(prefix='SYNTHETIC_',dir=ROOT/'round2/tests') as tmp:
 root=pathlib.Path(tmp);run=root/'trial';run.mkdir();settings={'run_id':'SYNTHETIC_trial','mixture':'periodic','profile_id':'synthetic','policy':'fixed','action':3,'split':'fit','instrumentation':'full','period_ms':10};(run/'settings.json').write_text(json.dumps(settings))
 rows=[dict(source='collector',cpu=0,kind='run_start',ts_ns='0',registry=[{'tid':10,'name':'periodic','queue':1}])]
 for index,name in enumerate(('sparse','continuous','drain')):rows.append(dict(source='workload',cpu=0,kind='phase',ts_ns=str(index*4*10**9),phase_index=index,cycle_id=0,phase_name=name,offered_rate_pps=100 if index==0 else 10000,offered_burst_packets=1,work_iterations=512,phase_duration_ns='4000000000',guard_ns='100000000'))
 rows.append(dict(source='bpf',cpu=1,kind='udp_wait',ts_ns='2000000000',tid=11,wait_ns='200'))
 for sec in (2,6):
  rows.append(dict(source='workload_udp',cpu=1,kind='udp_processing',ts_ns=str(sec*10**9),start_ns=str(sec*10**9-2000),finish_ns=str(sec*10**9),wall_ns='2000',cpu_ns='1500',packet_phase_index=0 if sec==2 else 1))
 for sec in range(1,9):rows.append(dict(source='collector',cpu=0,kind='sample',ts_ns=str(sec*10**9),elapsed_ns='1000000000',workload_ts_ns=str(sec*10**9),workload_elapsed_ns='1000000000',window_valid=True,compute_units=100,udp_packets_delta=200,udp_drops_delta=0,memory_bytes_delta=1000,periodic_completed_delta=100,periodic_misses_delta=1))
 rows.extend([dict(source='workload_periodic',cpu=1,kind='periodic_job',ts_ns='6000000000',release_ns='2000000000',first_user_ns='5999999000',finish_ns='6000000000',missed=True),dict(source='controller',cpu=0,kind='model_decision',ts_ns='1000000000',decision_id='11',decision_source='model',kernel_accepted=True),dict(source='choices',cpu=1,kind='scheduler_choice',ts_ns='2000000000',selection_id='1',decision_id='11',decision_used=1,waiting_cpu=1,waiting_io=1,queue_from_decision=1,origin=2)])
 rows.append(dict(source='collector',cpu=0,kind='run_end',ts_ns='9000000000'));seq={}
 for e in sorted(rows,key=lambda e:int(e['ts_ns'])):key=e['source'],e['cpu'];e.update(v=2,run_id=settings['run_id'],seq=seq.get(key,0));seq[key]=e['seq']+1
 (run/'events.jsonl').write_text(''.join(json.dumps(e)+'\n' for e in sorted(rows,key=lambda e:int(e['ts_ns']))));summary=analyze(run);assert summary['integrity']['valid'],summary
 assert summary['phases'][0]['udp_wake_p99_ns']==200
 assert summary['phases'][1]['udp_wake_count']==0 and summary['phases'][1]['udp_wake_p99_ns'] is None
 assert summary['phases'][1]['udp_process_wall_p99_ns']==2000 and summary['phases'][1]['compute_units_per_s']==100
 (run/'workload-final.json').write_text(json.dumps({'ts_ns':'10000000000','start_ns':'0','packet_phase_counts':[[0,90,85],[1,100,100]],'last_received_sequence':199,'last_processed_sequence':199,'udp_reordered':0,'udp_socket_drops':0}))
 (run/'sender.json').write_text(json.dumps({'drain_marker_ns':'8000000000','phases':[{'phase_index':0,'cycle_id':0,'name':'sparse','sent':100},{'phase_index':1,'cycle_id':0,'name':'continuous','sent':100}]}))
 analyzed=analyze(run);a,b=analyzed['phases'];assert a['periodic_release_cohort_completed_by_run_end']==1 and a['periodic_raw_jobs']==0;assert b['periodic_finished_carry_in_count']==1 and b['periodic_raw_jobs']==0 and b['periodic_finished_in_guard_response_p99_ns']==4000000000;assert a['periodic_nominal_releases_in_guard']==380 and a['periodic_release_cohort_unfinished_by_run_end']==379;assert a['actual_choices']['applied_when_both_waiting_source_model']==1
 delivery=analyzed['packet_delivery'];assert delivery['phases'][0]['sent_not_received_by_final_status']==10 and delivery['phases'][0]['received_unfinished_by_final_status']==5
 assert delivery['observed_post_offer_drain_ns']=='2000000000'
 profile=root/'profile.json';profile.write_text(json.dumps({'name':'synthetic','cycles':2,'phases':[{'name':'sparse','seconds':1,'rate':100,'burst':1,'work_iterations':1}]}))
 config={'seed':42,'repetitions':3,'profiles':[{'profile_id':'p1','path':'profile.json','split':'fit'},{'profile_id':'p2','path':'profile.json','split':'fit'}]};plan=generate(config,root);assert len(plan)==126 and plan==generate(config,root);assert len({r['run_id'] for r in plan})==126
 with unittest.mock.patch('subprocess.run',side_effect=subprocess.TimeoutExpired('SYNTHETIC_SSH',15)),contextlib.redirect_stdout(io.StringIO()):assert run_experiment.main(['eevdf','--run-id','SYNTHETIC_failed','--profile',str(profile),'--no-ui'],root)==1
 failed=json.loads((root/'round2/runs/SYNTHETIC_failed/summary.json').read_text());assert failed['failure_stage']=='board_probe' and not failed['integrity']['valid']
print('V2 synthetic tests passed: guarded raw per-phase metrics, zero-wake missing target with usable processing/compute, deterministic126-run plan and failed-run evidence.')
