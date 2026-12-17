"""Per-run evidence lifecycle. Metric computation stays in analyze_acceptance."""
import json,pathlib,datetime
import analyze_acceptance
LOG_NAMES=('events.jsonl','collector.stdout.jsonl','controller.stdout.jsonl','collector.stderr','controller.stderr','workload.log','sender.json','runner.log')
def atomic_json(path,value):
    temporary=path.with_name(path.name+'.tmp')
    temporary.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
    temporary.replace(path)
def create_run(root,run_id,settings):
    directory=pathlib.Path(root)/'evidence'/'runs'/run_id
    directory.mkdir(parents=True,exist_ok=False)
    for name in LOG_NAMES:(directory/name).touch()
    atomic_json(directory/'settings.json',settings)
    return directory

def write_summary(directory,status,failure_stage=None,error=None,event_counts=None):
    directory=pathlib.Path(directory)
    try:settings=json.loads((directory/'settings.json').read_text())
    except (OSError,ValueError):settings={}
    try:analysis=analyze_acceptance.analyze(directory)
    except Exception as exc:analysis={'valid':False,'errors':['analysis failed: '+str(exc)],'warnings':[]}
    errors=analysis.get('errors',[]);warnings=analysis.get('warnings',[])
    wait=analysis.get('udp_wait',{});compute=analysis.get('compute',{});control=analysis.get('controller',{})
    summary={'schema_version':1,'run_id':settings.get('run_id',directory.name),'policy':settings.get('policy',analysis.get('policy')),'status':status,'calibration':bool(settings.get('policy')=='calibrate'),'settings_ref':'settings.json','telemetry_contract_ref':'../../../common/PROTOCOL.md','failure_stage':failure_stage,'failure':error,'integrity':{'valid':analysis.get('valid',False),'excluded':analysis.get('excluded'),'error_count':len(errors),'errors':errors[:8],'warning_count':len(warnings),'warnings':warnings[:4],'telemetry_gap_count':len(analysis.get('telemetry_gaps',[]))},'metrics':{'udp_observations':wait.get('count'),'udp_wait_p50_ns':wait.get('p50_ns'),'udp_wait_p99_ns':wait.get('p99_ns'),'compute_units_per_s':compute.get('units_per_s'),'compute_coverage_fraction':compute.get('coverage_fraction'),'controller_cpu_percent':control.get('cpu_percent_of_one_core'),'model_cpu_percent':control.get('inference_cpu_percent_of_one_core'),'inference_count':control.get('inference_count'),'inference_p50_cpu_ns':control.get('inference_p50_cpu_ns'),'inference_p99_cpu_ns':control.get('inference_p99_cpu_ns')},'calibration_observations':analysis.get('calibration',{}),'kernel':{'accepted_decisions':control.get('kernel_accepted_decisions'),'decisions_in_window':control.get('decisions_in_window'),'override_counter_delta':control.get('override_counter_delta'),'override_counter_start':control.get('override_counter_start'),'override_counter_end':control.get('override_counter_end'),'override_scope':control.get('override_scope')},'event_counts':event_counts or {},'logs':{name:name for name in LOG_NAMES},'updated_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}
    atomic_json(directory/'summary.json',summary)
    return summary
