#!/usr/bin/env python3
"""Generate a reproducible manifest only. This script never accesses the board."""
import argparse,hashlib,json,pathlib,random,re

def generate(config,project):
 prefix=config.get('run_id_prefix','')
 if not isinstance(prefix,str)or(prefix and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,31}',prefix)):raise ValueError('run_id_prefix must be empty or1..32 filename-safe ASCII characters beginning with an alphanumeric')
 project=pathlib.Path(project);seed=int(config.get('seed',42));rng=random.Random(seed);plan_hash=hashlib.sha256(json.dumps(config,sort_keys=True,separators=(',',':')).encode()).hexdigest();runs=[]
 for profile in config['profiles']:
  split=profile['split'];profile_id=profile['profile_id'];profile_path=project/profile['path'];profile_sha=hashlib.sha256(profile_path.read_bytes()).hexdigest()
  if not re.fullmatch('[A-Za-z0-9_-]+',profile_id):raise ValueError('profile_id must be filename-safe')
  repetitions=int(profile.get('repetitions',config.get('repetitions',3)))
  if split=='final' and repetitions<3:raise ValueError('final comparisons require at least3 independent repetitions')
  for mixture in config.get('mixtures',['base','periodic','memory']):
   configurations=profile.get('configurations',config.get('configurations',{}).get(split))
   if configurations is None:configurations=[{'policy':'eevdf'}]+[{'policy':'fixed','action':i} for i in range(6)]
   if not any(c['policy']=='eevdf' for c in configurations):raise ValueError('each matched profile/mixture block requires EEVDF')
   base_order=list(configurations);rng.shuffle(base_order)
   for rep in range(1,repetitions+1):
    offset=(rep-1)%len(base_order);order=base_order[offset:]+base_order[:offset]
    for choice in order:
     policy=choice['policy'];action=choice.get('action')
     if policy=='explore' and split=='final':raise ValueError('exploration is calibration-only, never final')
     if action=='locked':action=config['fixed_action_by_mixture'][mixture]
     if policy=='fixed' and action not in range(6):raise ValueError('constant action must be0..5 or locked')
     suffix=policy+('_a'+str(action) if policy=='fixed' else '');run_id=f'{prefix}{split}_{mixture}_{profile_id}_r{rep:02d}_{suffix}';baseline=f'{prefix}{split}_{mixture}_{profile_id}_r{rep:02d}_eevdf'
     if len(run_id)>120:raise ValueError('generated run_id exceeds120characters')
     runs.append({'run_id':run_id,'path':'round2/runs/'+run_id,'split':split,'mixture':mixture,'profile_id':profile_id,'profile_path':profile['path'],'profile_sha256':profile_sha,'repetition':rep,'policy':policy,'action':action,'baseline_run_id':None if policy=='eevdf' else baseline,'reference_action':config.get('fixed_action_by_mixture',{}).get(mixture,3),'legacy_floor':config.get('legacy_floor_by_mixture',{}).get(mixture,0),'locked_plan_sha256':plan_hash,'plan_seed':seed})
 # Independent deterministic exploration permutations, frozen in each manifest row.
 for run in runs:
  # A campaign namespace does not change experimental exploration permutations.
  logical_id=run['run_id'][len(prefix):]
  if run['policy']=='explore':run['seed']=int(hashlib.sha256((str(seed)+':'+logical_id).encode()).hexdigest()[:8],16) & 0x7fffffff
  if config.get('campaign_id')is not None:run['campaign_id']=config['campaign_id']
 # Counterbalance within blocks, then randomize whole blocks without splitting paired repetitions.
 blocks={}
 for run in runs:blocks.setdefault((run['split'],run['mixture'],run['profile_id'],run['repetition']),[]).append(run)
 keys=list(blocks);rng.shuffle(keys);return [run for key in keys for run in blocks[key]]

def main():
 p=argparse.ArgumentParser();p.add_argument('--config',type=pathlib.Path,required=True);p.add_argument('--output',type=pathlib.Path,required=True);p.add_argument('--project',type=pathlib.Path,default=pathlib.Path(__file__).resolve().parents[2]);a=p.parse_args();config=json.loads(a.config.read_text());runs=generate(config,a.project);a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(runs,indent=2)+'\n');print(json.dumps({'runs':len(runs),'manifest':str(a.output),'seed':config.get('seed',42),'board_access':False}))
if __name__=='__main__':main()
