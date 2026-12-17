#!/usr/bin/env python3
"""Synthetic regression: deployed measurement version binds exact baseline matching."""
import copy,json,pathlib,sys,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'round2/scripts'))
from run_experiment import bind_measurement_settings,find_baseline
settings=dict(profile_sha256='SYNTHETIC_profile',mixture='base',experiment_cpu=1,control_cpu=0,workers=2,queue_assignment={'cpu0':0,'cpu1':0,'udp':1},period_ms=10,deadline_ms=3,periodic_work=32768,memory_mb=32,timing_sample_every=8,instrumentation='full',no_choices=False,warmup=2,drain=2,kernel='SYNTHETIC_kernel',policy='eevdf')
p={'artifacts':[{'path':'SYNTHETIC/'+n,'sha256':'SYNTHETIC_'+n} for n in ('workload-v2','collector-v2','trace-v2.bpf.o','controller')]};first=bind_measurement_settings(settings,p)
fixed=copy.deepcopy(settings);fixed['policy']='fixed';assert bind_measurement_settings(fixed,p)==first
changed=copy.deepcopy(p);changed['artifacts'][1]['sha256']='SYNTHETIC_new_collector';assert bind_measurement_settings(copy.deepcopy(settings),changed)!=first
controller=copy.deepcopy(p);controller['artifacts'][3]['sha256']='SYNTHETIC_new_controller';assert bind_measurement_settings(copy.deepcopy(settings),controller)==first
with tempfile.TemporaryDirectory(prefix='SYNTHETIC_MATCH_',dir=ROOT/'round2/tests') as name:
 root=pathlib.Path(name);directory=root/'round2/runs/baseline';directory.mkdir(parents=True);path=directory/'summary.json';summary=dict(run_id='SYNTHETIC_baseline',status='completed',integrity={'valid':True},settings=settings,phases=[{'phase_name':'sparse','valid':True,'compute_units_per_s':100}]);path.write_text(json.dumps(summary));assert find_baseline(root,fixed)['source_run_ids']==['SYNTHETIC_baseline']
 assert find_baseline(root,dict(fixed,locked_settings_sha256='SYNTHETIC_different_hash')) is None
 summary['aborted_campaign']=True;path.write_text(json.dumps(summary));assert find_baseline(root,fixed) is None
 del summary['aborted_campaign'];summary['settings']['aborted_campaign']=True;path.write_text(json.dumps(summary));assert find_baseline(root,fixed) is None
print('PASS deployed measurement hash baseline isolation, same policy-neutral hash, optional controller independence and aborted campaign exclusion.')
