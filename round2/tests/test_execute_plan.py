#!/usr/bin/env python3
"""Executor safety tests. Subprocesses are mocked: no board or network access."""
import contextlib,hashlib,importlib.util,io,json,pathlib,tempfile,types,unittest
from unittest import mock
SOURCE=pathlib.Path(__file__).resolve().parents[1]/'scripts/execute_plan.py'
spec=importlib.util.spec_from_file_location('execute_plan',SOURCE);e=importlib.util.module_from_spec(spec);spec.loader.exec_module(e)
class ExecutorTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).parent);self.addCleanup(self.tmp.cleanup);self.root=pathlib.Path(self.tmp.name).resolve();(self.root/'round2/scripts').mkdir(parents=True);(self.root/'round2/scripts/run_experiment.py').write_text('# fixture-only runner, never executed\n');self.profile=self.root/'profile.json';self.profile.write_text('{"name":"fixture"}\n');self.rows=[self.row('r1'),self.row('r2')];self.manifest=self.root/'plan.json';self.save();self.patch=mock.patch.object(e,'ROOT',self.root);self.patch.start();self.addCleanup(self.patch.stop)
 def row(self,rid):
  return dict(run_id=rid,profile_id='fixture',profile_path='profile.json',profile_sha256=hashlib.sha256(self.profile.read_bytes()).hexdigest(),policy='fixed',action=3,mixture='base',split='fit',repetition=1,reference_action=3,legacy_floor=45,seed=42,warmup=2,drain=2,period_ms=10,deadline_ms=3,periodic_work=4096,memory_mb=32,timing_sample_every=8,instrumentation='full',baseline_run_id='baseline')
 def save(self):self.manifest.write_text(json.dumps(self.rows))
 def evidence(self,row,status='completed',record=True):
  run=self.root/'round2/runs'/row['run_id'];run.mkdir(parents=True,exist_ok=True);settings=dict(row,matched_settings_sha256='settings-hash',kernel='fixture-kernel');(run/'settings.json').write_text(json.dumps(settings));summary=dict(status=status,integrity={'valid':status=='completed'},matched_settings_sha256='settings-hash',settings={k:settings[k]for k in('policy','mixture','split','repetition','profile_sha256','action','instrumentation','kernel')});(run/'summary.json').write_text(json.dumps(summary))
  if record:(run/'plan-record.json').write_text(json.dumps({'manifest_sha256':hashlib.sha256(self.manifest.read_bytes()).hexdigest(),'runner_sha256':hashlib.sha256((self.root/'round2/scripts/run_experiment.py').read_bytes()).hexdigest(),'record':row}))
  return run
 def call(self,**kwargs):
  with contextlib.redirect_stdout(io.StringIO()):return e.execute(self.manifest,**kwargs)
 def test_later_changed_profile_preflight_no_subprocess(self):
  self.rows[1]['profile_sha256']='changed';self.save()
  with mock.patch.object(e.subprocess,'run')as run:
   with self.assertRaisesRegex(RuntimeError,'profile changed'):self.call()
   run.assert_not_called()
 def test_existing_failed_refuses_resume_before_any_run(self):
  self.evidence(self.rows[1],status='failed')
  with mock.patch.object(e.subprocess,'run')as run:
   with self.assertRaisesRegex(RuntimeError,'invalid existing'):self.call(resume=True)
   run.assert_not_called()
 def test_existing_wrong_settings_rejected(self):
  runpath=self.evidence(self.rows[0])
  for key in ('action','reference_action','legacy_floor','seed','timing_sample_every','period_ms','warmup','instrumentation'):
   with self.subTest(key=key):
    settings=dict(self.rows[0],matched_settings_sha256='settings-hash',kernel='fixture-kernel');settings[key]='wrong';(runpath/'settings.json').write_text(json.dumps(settings))
    with mock.patch.object(e.subprocess,'run')as run:
     with self.assertRaisesRegex(RuntimeError,'mismatch '+key):self.call(resume=True)
     run.assert_not_called()
 def test_resume_provenance_required_and_matched(self):
  runpath=self.evidence(self.rows[0],record=False)
  with mock.patch.object(e.subprocess,'run')as run:
   with self.assertRaisesRegex(RuntimeError,'plan-record'):self.call(resume=True)
   self.evidence(self.rows[0]);record=json.loads((runpath/'plan-record.json').read_text());record['manifest_sha256']='old';(runpath/'plan-record.json').write_text(json.dumps(record))
   with self.assertRaisesRegex(RuntimeError,'provenance mismatch'):self.call(resume=True)
   run.assert_not_called()
 def test_subprocess_failure_stops_next_trial(self):
  with mock.patch.object(e.subprocess,'run',return_value=types.SimpleNamespace(returncode=2))as run:
   with self.assertRaisesRegex(RuntimeError,'failed subprocess r1'):self.call()
   self.assertEqual(run.call_count,1)
 def test_serial_execution_and_exact_resume(self):
  order=[];active=False
  def run(cmd,**kwargs):
   nonlocal active
   self.assertFalse(active);active=True;rid=cmd[cmd.index('--run-id')+1];row=next(r for r in self.rows if r['run_id']==rid);order.append(rid)
   self.assertEqual(kwargs['stdin'],e.subprocess.DEVNULL)
   if rid=='r2':self.assertTrue((self.root/'round2/runs/r1/plan-record.json').exists())
   self.evidence(row,record=False);active=False;return types.SimpleNamespace(returncode=0)
  with mock.patch.object(e.subprocess,'run',side_effect=run):self.assertEqual(self.call(),['r1','r2'])
  self.assertEqual(order,['r1','r2'])
  with mock.patch.object(e.subprocess,'run')as run:self.assertEqual(self.call(resume=True),['r1','r2']);run.assert_not_called()
 def test_summary_invalid_even_with_success_return_stops(self):
  def run(cmd,**kwargs):self.evidence(self.rows[0],status='incomplete',record=False);return types.SimpleNamespace(returncode=0)
  with mock.patch.object(e.subprocess,'run',side_effect=run)as launch:
   with self.assertRaisesRegex(RuntimeError,'invalid run r1'):self.call()
   self.assertEqual(launch.call_count,1)
 def test_unsafe_or_duplicate_id_refuses_before_subprocess(self):
  for rid in ('../escape','..','r1'):
   with self.subTest(rid=rid):
    self.rows[1]['run_id']=rid;self.save()
    with mock.patch.object(e.subprocess,'run')as run:
     with self.assertRaisesRegex(ValueError,'unsafe or duplicate'):self.call()
     run.assert_not_called()
if __name__=='__main__':unittest.main()
