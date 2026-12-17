#!/usr/bin/env python3
"""Single bounded v2 board trial. Root integrator invokes under exclusive lease."""
import argparse,collections,hashlib,json,math,os,pathlib,queue,shlex,socket,statistics,subprocess,sys,threading,time,traceback
from analyze_run import analyze
from artifact_manifest import freeze
from choice_wire import decode_choice_wire
ROOT=pathlib.Path(__file__).resolve().parents[2]
def save(path,value):
 tmp=path.with_name(path.name+'.tmp');tmp.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n');tmp.replace(path)
def bind_measurement_settings(settings,provenance):
 settings['choice_wire_decoder_sha256']=hashlib.sha256((ROOT/'round2/scripts/choice_wire.py').read_bytes()+(ROOT/'round2/kernel/trace-layout.json').read_bytes()).hexdigest()
 provenance['choice_wire_decoder']={'sha256':settings['choice_wire_decoder_sha256'],'version':1,'source':'round2/scripts/choice_wire.py','layout':'round2/kernel/trace-layout.json'}
 settings['measurement_artifact_sha256']={pathlib.Path(r['path']).name:r['sha256'] for r in provenance['artifacts'] if pathlib.Path(r['path']).name in ('workload-v2','collector-v2','trace-v2.bpf.o')}
 if len(settings['measurement_artifact_sha256'])!=3:raise ValueError('three measurement artifact hashes required')
 locked={k:settings[k] for k in ('profile_sha256','mixture','experiment_cpu','control_cpu','workers','queue_assignment','period_ms','deadline_ms','periodic_work','memory_mb','timing_sample_every','instrumentation','no_choices','warmup','drain','kernel','measurement_artifact_sha256','choice_wire_decoder_sha256')}
 settings['locked_settings_sha256']=hashlib.sha256(json.dumps(locked,sort_keys=True).encode()).hexdigest();settings['matched_settings_sha256']=settings['locked_settings_sha256']
 return settings['locked_settings_sha256']

def find_baseline(root,settings):
    rates=collections.defaultdict(list);sources=[]
    for path in (root/'round2/runs').glob('*/summary.json'):
        try:summary=json.loads(path.read_text())
        except (OSError,ValueError):continue
        if summary.get('aborted_campaign') or summary.get('settings',{}).get('aborted_campaign'):continue
        previous=summary.get('settings',{})
        if summary.get('status')!='completed' or not summary.get('integrity',{}).get('valid') or previous.get('policy')!='eevdf':continue
        if any(previous.get(k)!=settings.get(k) for k in ('mixture','profile_sha256','locked_settings_sha256')):continue
        usable=False
        for phase in summary.get('phases',[]):
            rate=phase.get('compute_units_per_s')
            if phase.get('valid') and rate is not None:rates[phase['phase_name']].append(rate);usable=True
        if usable:sources.append(summary['run_id'])
    return {'settings_sha256':settings['locked_settings_sha256'],'profile_sha256':settings['profile_sha256'],'mixture':settings['mixture'],'phases':{name:{'compute_units_per_s':statistics.median(values)} for name,values in rates.items()},'source_run_ids':sources} if sources else None

def main(argv=None,root=ROOT):
 p=argparse.ArgumentParser();p.add_argument('policy',choices=['eevdf','fixed','legacy','linear','dt','gbt','explore']);p.add_argument('--run-id',required=True);p.add_argument('--profile',type=pathlib.Path,required=True);p.add_argument('--mixture',choices=['base','periodic','memory'],default='base');p.add_argument('--split',choices=['pilot','fit','selection','final','overhead'],default='pilot');p.add_argument('--repetition',type=int,default=1);p.add_argument('--action',type=int,choices=range(6),default=3);p.add_argument('--reference-action',type=int,choices=range(6),default=3);p.add_argument('--seed',type=int,default=42);p.add_argument('--legacy-floor',type=float,default=0);p.add_argument('--warmup',type=float,default=2);p.add_argument('--drain',type=float,default=2);p.add_argument('--period-ms',type=int,default=10);p.add_argument('--deadline-ms',type=int,default=3);p.add_argument('--periodic-work',type=int,default=32768);p.add_argument('--memory-mb',type=int,default=32);p.add_argument('--timing-sample-every',type=int,default=8);p.add_argument('--instrumentation',choices=['full','none'],default='full');p.add_argument('--no-choices',action='store_true');p.add_argument('--no-ui',action='store_true');p.add_argument('--baseline-run-id');a=p.parse_args(argv)
 if not a.run_id.replace('_','').replace('-','').isalnum() or a.warmup<0 or a.drain<0 or not math.isfinite(a.legacy_floor) or a.legacy_floor<0:p.error('invalid settings')
 if a.policy=='explore' and a.split not in ('fit','selection','pilot'):p.error('explore is calibration-only, never final/overhead')
 root=pathlib.Path(root);profile_bytes=a.profile.read_bytes();profile=json.loads(profile_bytes);phase_seconds=sum(float(x['seconds']) for x in profile['phases'])*int(profile.get('cycles',2));total=math.ceil(a.warmup+phase_seconds+a.drain+3)
 settings=vars(a).copy();settings.update(profile=str(a.profile),profile_id=profile['name'],profile_sha256=hashlib.sha256(profile_bytes).hexdigest(),experiment_cpu=1,control_cpu=0,workers=2,udp_port=9000,phase_control_port=9001,compute_batch_iterations=4096,queue_assignment={'cpu0':0,'cpu1':0,'udp':1,'periodic':1,'memory':0},duration_seconds=total,model=a.policy if a.policy not in ('eevdf','fixed','explore') else None,kernel=None)
 directory=root/'round2/runs'/a.run_id;directory.mkdir(parents=True,exist_ok=False);(directory/'profile.json').write_bytes(profile_bytes)
 names=['events.jsonl','collector.stdout.jsonl','workload.stdout.jsonl','controller.stdout.jsonl','collector.stderr','workload.stderr','controller.stderr','sender.json','sender.stderr','runner.log','workload-final.json','artifacts.json']
 for name in names:(directory/name).touch()
 save(directory/'settings.json',settings)
 target='root@192.168.100.51';remote='/tmp/a10-v2/bin';gate='/tmp/a10-v2/'+a.run_id+'.go';q=queue.Queue();children=[];threads=[];sender=None;sender_out=None;sender_err=None;ui=None;stage='board_probe';failure=None;counts=collections.Counter();status='failed';trace_on=False
 def ssh(command):return subprocess.run(['ssh','-n','-o','BatchMode=yes','-o','ConnectTimeout=8',target,command],stdin=subprocess.DEVNULL,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=15).stdout
 def reader(proc,source):
  try:
   with (directory/(source+'.stdout.jsonl')).open('a') as raw:
    for line in proc.stdout:raw.write(line);raw.flush();q.put((source,line))
  finally:q.put((source,None))
 def spawn(command,source):
  pidfile='/tmp/a10-v2/'+a.run_id+'.'+source+'.pid';command='echo $$ > '+shlex.quote(pidfile)+'; exec '+command;err=(directory/(source+'.stderr')).open('w');proc=subprocess.Popen(['ssh','-n','-o','BatchMode=yes',target,command],stdout=subprocess.PIPE,stderr=err,stdin=subprocess.DEVNULL,text=True,bufsize=1);children.append((proc,err,pidfile));thread=threading.Thread(target=reader,args=(proc,source),daemon=True);threads.append(thread);thread.start();return proc
 try:
  settings['kernel']=ssh('uname -r').strip();save(directory/'settings.json',settings)
  stage='artifact_provenance';provenance,binaries=freeze(root);save(directory/'artifacts.json',provenance);settings['deployment_bundle_sha256']=provenance['deployment_bundle_sha256'];settings['source_snapshot_sha256']=provenance['source_snapshot_sha256'];bind_measurement_settings(settings,provenance);save(directory/'artifacts.json',provenance);(directory/'choice_wire.py').write_bytes((root/'round2/scripts/choice_wire.py').read_bytes());(directory/'trace-layout.json').write_bytes((root/'round2/kernel/trace-layout.json').read_bytes());save(directory/'settings.json',settings)
  stage='deployment';ssh('mkdir -p '+remote);subprocess.run(['scp','-O','-q',*map(str,binaries),target+':'+remote+'/'],check=True,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=60)
  stage='deployment_verify';verified={}
  for artifact in provenance['artifacts']:
   name=pathlib.Path(artifact['path']).name;actual=ssh('sha256sum '+shlex.quote(remote+'/'+name)).split()[0]
   if actual!=artifact['sha256']:raise RuntimeError('deployed artifact checksum mismatch '+name)
   verified[name]=actual
  provenance['remote_verification']=verified;save(directory/'artifacts.json',provenance)
  ssh('rm -f /tmp/a10-v2/workload.json /tmp/a10-v2/stats.json; if [ -w /sys/kernel/debug/adaptive/instrument ]; then echo 0 > /sys/kernel/debug/adaptive/instrument; fi')
  stage='workload_ready';enroll=' --enroll' if a.policy!='eevdf' else '';command=f'{remote}/workload-v2 --run-id {a.run_id} --mixture {a.mixture} --seconds {total} --start-file {gate} --period-ms {a.period_ms} --deadline-ms {a.deadline_ms} --periodic-work {a.periodic_work} --memory-mb {a.memory_mb} --timing-sample-every {a.timing_sample_every} --instrumentation {a.instrumentation}{enroll}'
  workload=spawn(command,'workload')
  for _ in range(100):
   try:
    registry=json.loads(ssh('cat /tmp/a10-v2/workload.json'))
    if registry.get('udp_tid',0)>0 and not registry.get('running'):break
   except (subprocess.CalledProcessError,ValueError):pass
   if workload.poll() is not None:raise RuntimeError('workload exited before registry ready')
   time.sleep(.1)
  else:raise RuntimeError('workload readiness timeout')
  stage='ui_connect'
  if not a.no_ui:ui=socket.create_connection(('127.0.0.1',8766),timeout=5);ui.settimeout(5)
  stage='collector_attach';options=' --no-bpf' if a.instrumentation=='none' else '' if a.no_choices else ' --choices';collector=spawn(f'{remote}/collector-v2 --object {remote}/trace-v2.bpf.o --run-id {a.run_id} --policy {a.policy} --seconds {total+1}{options}','collector');active={'workload','collector'};deadline=time.monotonic()+total+30
  with (directory/'events.jsonl').open('a') as events:
   while active:
    if time.monotonic()>deadline:raise TimeoutError('bounded trial deadline exceeded')
    try:source,line=q.get(timeout=.5)
    except queue.Empty:
     if collector.poll() not in (None,0):raise RuntimeError('collector failed; see collector.stderr')
     continue
    if line is None:
     active.discard(source)
     if source=='workload' and trace_on:ssh('echo 0 > /sys/kernel/debug/adaptive/instrument');trace_on=False
     continue
    event=decode_choice_wire(json.loads(line));event['run_id']=a.run_id;event['v']=2
    if event.get('source')=='controller':event['cpu']=0
    if event.get('kind')=='run_start':
     event.update(settings=settings,registry=registry['registry'],mixture=a.mixture,profile_id=profile['name'],split=a.split,repetition=a.repetition,locked_settings_sha256=settings['locked_settings_sha256'],matched_settings_sha256=settings['locked_settings_sha256'])
     baseline=find_baseline(root,settings)
     if baseline:event['eevdf_phase_baseline']=baseline
     mode='observe' if a.policy=='eevdf' else 'explore' if a.policy=='explore' else 'fixed' if a.policy=='fixed' else 'adaptive';model=a.policy if mode=='adaptive' else 'legacy';seed_option=f' --seed {a.seed}' if mode=='explore' else '';spawn(f'{remote}/controller --mode {mode} --model {model} --action {a.action}{seed_option} --legacy-floor {a.legacy_floor} --stats /tmp/a10-v2/stats.json --run-id {a.run_id} --seconds {total+2} --cpu 0','controller');active.add('controller')
     if a.instrumentation=='full' and not a.no_choices:
      preference=a.reference_action%2;slice_ns=(250000,250000,1000000,1000000,4000000,4000000)[a.reference_action];ssh(f'echo "{preference} {slice_ns}" > /sys/kernel/debug/adaptive/reference; echo "1 1" > /sys/kernel/debug/adaptive/instrument');trace_on=True
     ssh('touch '+gate);sender_out=(directory/'sender.json').open('w');sender_err=(directory/'sender.stderr').open('w');sender=subprocess.Popen([sys.executable,str(root/'round2/measurement/udp_sender.py'),'--profile',str(directory/'profile.json'),'--start-delay',str(a.warmup),'--drain-seconds',str(a.drain)],stdin=subprocess.DEVNULL,stdout=sender_out,stderr=sender_err);stage='running'
    counts[event['kind']]+=1;line=json.dumps(event,separators=(',',':'))+'\n';events.write(line);events.flush()
    if ui:ui.sendall(line.encode())
  stage='completion'
  for proc,err,pidfile in children:
   if proc.wait(timeout=5):raise RuntimeError('board process failed; inspect source stderr')
  if not sender or sender.wait(timeout=5):raise RuntimeError('sender missing or failed')
  sender_out.close();sender_out=None;sender_err.close();sender_err=None;sender_report=json.loads((directory/'sender.json').read_text())
  if sender_report['errors']:raise RuntimeError('sender datagram errors')
  status='completed'
 except (Exception,KeyboardInterrupt) as exc:
  failure={'stage':stage,'type':type(exc).__name__,'message':str(exc)}
  with (directory/'runner.log').open('a') as f:f.write(traceback.format_exc());f.write('\n'+str(getattr(exc,'stderr','')))
 finally:
  if ui:ui.close()
  if trace_on:
   try:ssh('echo 0 > /sys/kernel/debug/adaptive/instrument')
   except Exception:pass
  if sender and sender.poll() is None:sender.terminate();sender.wait(timeout=5)
  if sender_out:sender_out.close()
  if sender_err:sender_err.close()
  for proc,err,pidfile in children:
   if proc.poll() is None:
    try:ssh('p=$(cat '+shlex.quote(pidfile)+'); case $p in ""|*[!0-9]*) exit 1;; esac; kill -TERM "$p" 2>/dev/null || true')
    except Exception:pass
    proc.terminate()
   try:proc.wait(timeout=5)
   except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
   err.close()
  for thread in threads:thread.join(timeout=2)
  if children:
   try:
    final_status=json.loads(ssh('cat /tmp/a10-v2/workload.json'));save(directory/'workload-final.json',final_status)
   except Exception as exc:
    with (directory/'runner.log').open('a') as log:log.write('Final status retrieval: '+str(exc)+'\n')
  try:summary=analyze(directory)
  except Exception as exc:summary={'schema_version':2,'run_id':a.run_id,'integrity':{'valid':False,'errors':['analysis error: '+str(exc)]},'phases':[]}
  summary.update(status=status,failure=failure,failure_stage=failure['stage'] if failure else None,logs={name:name for name in names},settings_ref='settings.json',not_training=a.split in ('pilot','overhead'),not_acceptance=a.split!='final');save(directory/'summary.json',summary)
 print(json.dumps({'run_id':a.run_id,'status':status,'valid':summary['integrity']['valid'],'summary':str(directory/'summary.json')}),flush=True);return 0 if status=='completed' else 1
if __name__=='__main__':raise SystemExit(main())
