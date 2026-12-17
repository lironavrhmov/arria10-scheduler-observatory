#!/usr/bin/env python3
"""Root integrator's board runner: raw journals plus compact per-run summary."""
import argparse,json,math,os,pathlib,queue,shlex,socket,subprocess,sys,threading,time,traceback
from run_artifacts import atomic_json,create_run,write_summary
ROOT=pathlib.Path(__file__).resolve().parents[1]
def parse_args(argv=None):
    p=argparse.ArgumentParser();p.add_argument('policy',choices=['eevdf','fixed','adaptive','calibrate']);p.add_argument('--run-id',required=True);p.add_argument('--seconds',type=int,default=60);p.add_argument('--warmup',type=int,default=5);p.add_argument('--rate',type=int,default=1000);p.add_argument('--burst',type=int,default=10);p.add_argument('--floor',type=float,default=0);p.add_argument('--seed',type=int,default=42);p.add_argument('--no-ui',action='store_true');a=p.parse_args(argv)
    if not a.run_id.replace('_','').replace('-','').isalnum() or a.seconds<1 or a.warmup<0 or a.rate<=0 or a.burst<=0 or not math.isfinite(a.floor) or a.floor<0:p.error('invalid run settings')
    return a

def run(a,root=ROOT):
    root=pathlib.Path(root);target='root@192.168.100.51';remote='/tmp/a10-adaptive';total=a.seconds+a.warmup+3
    outdir=root/'evidence';outdir.mkdir(exist_ok=True);journal=outdir/(a.run_id+'.jsonl')
    if journal.exists() or journal.is_symlink():raise RuntimeError('run ID already exists')
    settings={'run_id':a.run_id,'policy':a.policy,'experiment_cpu':1,'control_cpu':0,'workers':2,'udp_rate_pps':a.rate,'udp_burst_packets':a.burst,'udp_payload_bytes':64,'duration_seconds':a.seconds,'warmup_seconds':a.warmup,'measurement':'bpf_sched_wakeup_to_sched_switch','compute_batch_iterations':4096,'kernel':None,'seed':a.seed,'controller_throughput_floor':a.floor,'ui_enabled':not a.no_ui}
    directory=create_run(root,a.run_id,settings)
    # Legacy flat journals remain available to the existing UI/integration readers.
    aliases={journal:'events.jsonl',outdir/(a.run_id+'.sender.json'):'sender.json'}
    for source in ('collector','controller'):aliases[outdir/(a.run_id+'.'+source+'.stderr')]=source+'.stderr'
    q=queue.Queue();children=[];remote_workloads=[];remote_pidfiles=[];readers=[];ui=None;sender=None;sendlog=None;counts={};stage='initialize';failure=None;status='failed'
    def ssh(command):
        return subprocess.run(['ssh','-n','-o','BatchMode=yes','-o','ConnectTimeout=8',target,command],stdin=subprocess.DEVNULL,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=15).stdout
    def record_reader(proc,source):
        try:
            with (directory/(source+'.stdout.jsonl')).open('a') as raw:
                for line in proc.stdout:raw.write(line);raw.flush();q.put((source,line))
        finally:q.put((source,None))
    def spawn_stream(command,source):
        pidfile=f'{remote}/{a.run_id}.{source}.pid';command=f'echo $$ > {shlex.quote(pidfile)}; exec '+command
        err=(directory/(source+'.stderr')).open('w')
        proc=subprocess.Popen(['ssh','-n','-o','BatchMode=yes',target,command],stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=err,text=True,bufsize=1)
        children.append((proc,err,source));remote_pidfiles.append((proc,pidfile))
        thread=threading.Thread(target=record_reader,args=(proc,source),daemon=True);readers.append(thread);thread.start();return proc
    try:
        for alias,name in aliases.items():alias.symlink_to(os.path.relpath(directory/name,alias.parent))
        stage='board_probe';kernel=ssh('uname -r').strip();settings['kernel']=kernel;atomic_json(directory/'settings.json',settings)
        stage='deployment';ssh('mkdir -p '+remote)
        src=[root/'measurement/bin'/n for n in ('workload','collector','trace.bpf.o')]+[root/'control/controller']
        deploy=subprocess.run(['scp','-O','-q',*map(str,src),target+':'+remote+'/'],check=True,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,timeout=60)
        with (directory/'runner.log').open('a') as f:f.write(deploy.stdout+deploy.stderr)
        ssh('rm -f /tmp/adaptive-workload.json /tmp/adaptive-stats.json')
        gate=remote+'/'+a.run_id+'.go';enroll=' --enroll' if a.policy!='eevdf' else ''
        wp=ssh(f'{remote}/workload --seconds {total} --workers 2 --cpu 1 --port 9000 --start-file {gate}{enroll} > {remote}/{a.run_id}.workload.log 2>&1 < /dev/null & echo $!').strip()
        if not wp.isdigit():raise RuntimeError('invalid workload PID')
        remote_workloads.append(wp);stage='workload_ready'
        for _ in range(80):
            try:
                w=json.loads(ssh('cat /tmp/adaptive-workload.json'))
                if w.get('udp_tid',0)>0 and not w.get('running'):break
            except (subprocess.CalledProcessError,ValueError):pass
            time.sleep(.1)
        else:raise RuntimeError('workload not ready; '+ssh(f'cat {remote}/{a.run_id}.workload.log'))
        stage='ui_connect'
        if not a.no_ui:ui=socket.create_connection(('127.0.0.1',8766),timeout=5);ui.settimeout(5)
        stage='telemetry_attach'
        collector=spawn_stream(f'{remote}/collector --object {remote}/trace.bpf.o --run-id {a.run_id} --policy '+('fixed' if a.policy=='calibrate' else a.policy)+f' --seconds {total+1} --cpu 1','collector')
        active={'collector'};deadline=time.monotonic()+total+25
        with (directory/'events.jsonl').open('a') as log:
            while active:
                if time.monotonic()>deadline:raise TimeoutError('experiment exceeded bound')
                try:source,line=q.get(timeout=.5)
                except queue.Empty:
                    if collector.poll() not in (None,0):raise RuntimeError('collector failed; see collector.stderr')
                    continue
                if line is None:active.discard(source);continue
                e=json.loads(line)
                if e.get('source')=='controller':e['cpu']=0
                if e['kind']=='run_start':
                    if a.policy!='eevdf':spawn_stream(f'{remote}/controller --mode {a.policy} --run-id {a.run_id} --seconds {total+2} --cpu 0 --seed {a.seed} --min-throughput {a.floor}','controller');active.add('controller')
                    ssh('touch '+gate)
                    for _ in range(30):
                        w=json.loads(ssh('cat /tmp/adaptive-workload.json'))
                        if int(w.get('start_ns','0'))>0:break
                        time.sleep(.02)
                    else:raise RuntimeError('start gate failed')
                    start_ns=int(w['start_ns']);settings.update(workload_start_ns=str(start_ns),measurement_start_ns=str(start_ns+a.warmup*10**9),measurement_end_ns=str(start_ns+(a.warmup+a.seconds)*10**9));atomic_json(directory/'settings.json',settings)
                    e.update(policy=a.policy,settings=settings,cpu_tids=w['cpu_tids'],udp_tid=w['udp_tid'],kernel_release=kernel,workload_start_ns=settings['workload_start_ns'],measurement_start_ns=settings['measurement_start_ns'],measurement_end_ns=settings['measurement_end_ns'],calibration=a.policy=='calibrate')
                    sendlog=(directory/'sender.json').open('w');sender=subprocess.Popen([sys.executable,str(root/'measurement/udp_sender.py'),'--seconds',str(total-1),'--rate',str(a.rate),'--burst',str(a.burst),'--bytes','64'],stdout=sendlog,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL);stage='running'
                counts[e['kind']]=counts.get(e['kind'],0)+1;line=json.dumps(e,separators=(',',':'))+'\n';log.write(line);log.flush()
                if ui:ui.sendall(line.encode())
        stage='process_completion'
        for proc,err,source in children:
            rc=proc.wait(timeout=5);err.flush()
            if rc:raise RuntimeError(f'{source} failed rc={rc}; see {source}.stderr')
        stage='sender_completion'
        if sender:
            rc=sender.wait(timeout=5);sendlog.close();sendlog=None
            if rc:raise RuntimeError(f'UDP sender failed rc={rc}')
            sender_report=json.loads((directory/'sender.json').read_text())
            if sender_report.get('errors',0):raise RuntimeError('UDP sender reported send errors')
            if sender_report.get('late_bursts',0):print('WARNING: sender missed burst deadlines; inspect sender.json',file=sys.stderr)
        status='completed';stage='finalize'
    except (Exception,KeyboardInterrupt) as exc:
        failure={'type':type(exc).__name__,'message':str(exc)}
        with (directory/'runner.log').open('a') as f:
            f.write(traceback.format_exc())
            if isinstance(exc,subprocess.CalledProcessError):f.write('\nstdout:\n'+str(exc.stdout or '')+'\nstderr:\n'+str(exc.stderr or ''))
    finally:
        if ui:ui.close()
        if sender and sender.poll() is None:
            sender.terminate()
            try:sender.wait(timeout=5)
            except subprocess.TimeoutExpired:sender.kill();sender.wait(timeout=5)
        if sendlog:sendlog.close()
        for proc,pidfile in remote_pidfiles:
            if proc.poll() is None:
                try:ssh('if [ -r '+shlex.quote(pidfile)+' ]; then p=$(cat '+shlex.quote(pidfile)+'); case $p in ""|*[!0-9]*) exit 1;; esac; kill -TERM "$p" 2>/dev/null || true; fi')
                except Exception:pass
        for pid in remote_workloads:
            try:ssh('if [ -r /proc/'+pid+'/cmdline ] && tr "\\000" " " < /proc/'+pid+'/cmdline | grep -F -- '+shlex.quote('--start-file '+gate)+' >/dev/null; then kill -TERM '+pid+' 2>/dev/null || true; fi')
            except Exception:pass
        for proc,err,source in children:
            if proc.poll() is None:proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
            err.close()
        for thread in readers:thread.join(timeout=2)
        if remote_workloads:
            try:(directory/'workload.log').write_text(ssh('cat '+shlex.quote(remote+'/'+a.run_id+'.workload.log')))
            except Exception as exc:
                with (directory/'runner.log').open('a') as f:f.write('Workload log retrieval failed: '+str(exc)+'\n')
        summary=write_summary(directory,status,stage if failure else None,failure,counts)
    print(json.dumps({'run_id':a.run_id,'status':status,'integrity_valid':summary['integrity']['valid'],'failure_stage':summary['failure_stage'],'summary':str(directory/'summary.json')}),flush=True)
    return 0 if status=='completed' else 1

def main(argv=None,root=ROOT):return run(parse_args(argv),root)
if __name__=='__main__':raise SystemExit(main())
