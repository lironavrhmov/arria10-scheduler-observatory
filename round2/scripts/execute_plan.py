#!/usr/bin/env python3
"""Serial board-owner executor. Never overlaps trials or replaces existing runs."""
import argparse,hashlib,json,pathlib,re,subprocess,sys,time
ROOT=pathlib.Path(__file__).resolve().parents[2]
FORWARDED=('mixture','split','repetition','action','reference_action','legacy_floor','baseline_run_id','warmup','drain','period_ms','deadline_ms','periodic_work','memory_mb','timing_sample_every','instrumentation','seed')

def read_json(path):
 try:return json.loads(path.read_text())
 except (OSError,ValueError)as exc:raise RuntimeError('missing or invalid evidence: '+str(path))from exc

def validate_existing(run,row,digest,runner_digest):
 summary=read_json(run/'summary.json');settings=read_json(run/'settings.json')
 if summary.get('status')!='completed' or summary.get('integrity',{}).get('valid')is not True:raise RuntimeError('cannot skip invalid existing run: '+str(run))
 for key in ('run_id','policy','profile_id','profile_sha256')+FORWARDED:
  # Runner defaults are irrelevant only when the manifest did not specify them.
  if row.get(key)is not None and settings.get(key)!=row[key]:raise RuntimeError('existing run mismatch '+key+': '+str(run))
 for key in ('policy','mixture','split','repetition','profile_sha256','action','instrumentation','kernel'):
  if key in summary.get('settings',{})and summary['settings'][key]!=settings.get(key):raise RuntimeError('summary/settings mismatch '+key+': '+str(run))
 if summary.get('matched_settings_sha256')!=settings.get('matched_settings_sha256') or not settings.get('matched_settings_sha256'):raise RuntimeError('summary/settings digest mismatch: '+str(run))
 record=read_json(run/'plan-record.json')
 if record.get('manifest_sha256')!=digest or record.get('record')!=row or record.get('runner_sha256')!=runner_digest:raise RuntimeError('existing plan/runner provenance mismatch: '+str(run))

def check_frozen(path):
 if path is None:return None
 frozen=read_json(pathlib.Path(path))
 if not frozen:raise RuntimeError('empty frozen source manifest')
 for name,digest in frozen.items():
  source=(ROOT/name).resolve()
  if ROOT.resolve()not in source.parents or hashlib.sha256(source.read_bytes()).hexdigest()!=digest:raise RuntimeError('frozen source changed: '+name)
 return frozen

def execute(manifest_path,resume=False,no_ui=False,limit=None,frozen_sources=None):
 frozen=check_frozen(frozen_sources)
 manifest_path=pathlib.Path(manifest_path);raw=manifest_path.read_bytes();manifest=json.loads(raw)
 if not isinstance(manifest,list)or not manifest:raise ValueError('manifest must be a nonempty run list')
 if limit is not None and limit<=0:raise ValueError('limit must be positive')
 digest=hashlib.sha256(raw).hexdigest();runner=ROOT/'round2/scripts/run_experiment.py';runner_digest=hashlib.sha256(runner.read_bytes()).hexdigest();progress=manifest_path.with_suffix('.progress.json');done=[];trials=manifest[:limit];seen=set()
 # Validate the entire requested batch before the first board-changing subprocess.
 for row in trials:
  rid=row['run_id']
  if not isinstance(rid,str)or not re.fullmatch(r'[A-Za-z0-9_.-]{1,120}',rid)or rid in ('.','..')or rid in seen:raise ValueError('unsafe or duplicate run_id')
  seen.add(rid);profile=(ROOT/row['profile_path']).resolve()
  if ROOT.resolve()not in profile.parents:raise ValueError('profile outside project')
  if hashlib.sha256(profile.read_bytes()).hexdigest()!=row['profile_sha256']:raise RuntimeError('profile changed: '+str(profile))
  run=ROOT/'round2/runs'/rid
  if run.exists():
   if not resume:raise RuntimeError('run already exists: '+str(run))
   validate_existing(run,row,digest,runner_digest)
   if frozen is not None and read_json(run/'plan-record.json').get('frozen_sources')!=frozen:raise RuntimeError('existing frozen source provenance mismatch')
 for row in trials:
  if check_frozen(frozen_sources)!=frozen:raise RuntimeError("frozen manifest changed")
  run=ROOT/'round2/runs'/row['run_id'];profile=ROOT/row['profile_path']
  if run.exists():done.append(row['run_id']);continue
  # Recheck immediately before launch in case files changed after preflight.
  if hashlib.sha256(profile.read_bytes()).hexdigest()!=row['profile_sha256']:raise RuntimeError('profile changed: '+str(profile))
  if hashlib.sha256(runner.read_bytes()).hexdigest()!=runner_digest:raise RuntimeError('runner changed during batch')
  cmd=[sys.executable,str(runner),row['policy'],'--run-id',row['run_id'],'--profile',str(profile)]
  for key in FORWARDED:
   if row.get(key)is not None:cmd.extend(['--'+key.replace('_','-'),str(row[key])])
  if no_ui:cmd.append('--no-ui')
  print(json.dumps({'event':'start','index':len(done)+1,'total':len(trials),'run_id':row['run_id']}),flush=True)
  result=subprocess.run(cmd,cwd=ROOT,stdin=subprocess.DEVNULL)
  if result.returncode:raise RuntimeError('stopped at failed subprocess '+row['run_id']+' rc='+str(result.returncode))
  summary=read_json(run/'summary.json')
  if summary.get('status')!='completed' or summary.get('integrity',{}).get('valid')is not True:raise RuntimeError('stopped at failed or invalid run '+row['run_id'])
  (run/'plan-record.json').write_text(json.dumps({'manifest_sha256':digest,'runner_sha256':runner_digest,'record':row,'frozen_sources':frozen},indent=2)+'\n')
  validate_existing(run,row,digest,runner_digest);done.append(row['run_id'])
  tmp=progress.with_suffix('.tmp');tmp.write_text(json.dumps({'manifest_sha256':digest,'completed':done,'total':len(trials),'updated_unix':time.time()},indent=2)+'\n');tmp.replace(progress)
  print(json.dumps({'event':'completed','count':len(done),'total':len(trials),'run_id':row['run_id']}),flush=True)
 return done

def main():
 p=argparse.ArgumentParser();p.add_argument('--manifest',type=pathlib.Path,required=True);p.add_argument('--resume',action='store_true');p.add_argument('--no-ui',action='store_true');p.add_argument('--limit',type=int);p.add_argument('--frozen-sources',type=pathlib.Path);a=p.parse_args();execute(a.manifest,a.resume,a.no_ui,a.limit,a.frozen_sources)
if __name__=='__main__':main()
