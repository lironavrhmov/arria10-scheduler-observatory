#!/usr/bin/env python3
"""Synthetic filesystem fixtures only: provenance integrity and paired statistics."""
import json,pathlib,sys,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'round2/scripts'))
import artifact_manifest as artifact
from analyze_overhead import analyze
with tempfile.TemporaryDirectory(prefix='SYNTHETIC_REPRO_',dir=ROOT/'round2/tests') as name:
 root=pathlib.Path(name)
 for group,spec in artifact.GROUPS.items():
  for path in spec['sources']+spec['outputs']:
   p=root/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('SYNTHETIC '+path)
  artifact.build(group,'begin',root);artifact.build(group,'finish',root)
 provenance,files=artifact.freeze(root);assert len(files)==4 and all(p.exists() for p in files)
 assert provenance['source_snapshot_sha256'] and provenance['build_manifests'][1]['sources'][-1]['path']=='round2/models/model_bundle.h'
 # Replacing a nearby operational header cannot change the recorded build-time input.
 (root/'round2/models/model_bundle.h').write_text('SYNTHETIC new header')
 again,_=artifact.freeze(root);assert again['source_snapshot_sha256']==provenance['source_snapshot_sha256']
 manifest=provenance['build_manifests'][1];captured=root/'round2/artifacts/build-sources'/manifest['source_snapshot_sha256']/'round2/models/model_bundle.h';assert captured.read_text()=='SYNTHETIC round2/models/model_bundle.h'
 binary=root/artifact.GROUPS['control']['outputs'][0];binary.write_text('SYNTHETIC changed binary')
 try:artifact.freeze(root)
 except RuntimeError as exc:assert 'binary differs' in str(exc)
 else:raise AssertionError('changed executable accepted')
 artifact.build('control','begin',root);(root/'round2/control/controller.c').write_text('SYNTHETIC changed during build')
 try:artifact.build('control','finish',root)
 except RuntimeError as exc:assert 'source changed while compiling' in str(exc)
 else:raise AssertionError('source race accepted')
 trials=[]
 for repetition in (1,2,3):
  for mode in ('full','none'):
   path=root/f'{repetition}_{mode}';path.mkdir();settings=dict(profile_sha256='SYNTHETIC_profile',mixture='base',policy='fixed',action=3,repetition=repetition,period_ms=10,deadline_ms=3,periodic_work=32768,memory_mb=32,warmup=2,drain=2,timing_sample_every=8,kernel='SYNTHETIC_kernel',split='overhead',instrumentation=mode)
   phases=[dict(phase_index=0,cycle_id=0,phase_name='sparse',valid=True,compute_units_per_s=95 if mode=='full' else 100,controller_cpu_percent=1.2 if mode=='full' else 1.,model_cpu_percent=.1)]
   (path/'settings.json').write_text(json.dumps(settings));(path/'summary.json').write_text(json.dumps(dict(run_id=path.name,status='completed',integrity={'valid':True},phases=phases)));trials.append(path)
 result=analyze(trials);assert result['all_groups_sufficient'] and len(result['pairs'])==3;assert result['groups'][0]['independent_repetition_count']==3;assert abs(result['groups'][0]['compute_change_percent_median']+5)<1e-9;assert abs(result['pairs'][0]['controller_cpu_percentage_point_change']-.2)<1e-9
 assert not analyze(trials[:-1])['all_groups_sufficient'];assert analyze(trials[:-1])['unpaired']
 # Three cycles in only one repetition are not three independent repetitions.
 assert not analyze(trials[:2])['groups'][0]['minimum_repetitions_met']
print('PASS synthetic reproducibility: immutable snapshots, exact model build inputs, binary mutation and source-race rejection; overhead three-pair sufficiency, missing-pair rejection and CPU0 deltas.')
