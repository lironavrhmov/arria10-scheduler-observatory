#!/usr/bin/env python3
"""Validate recorded evidence, recompute exact run p50/p99 from raw waits.
Missing telemetry invalidates results rather than silently producing acceptance claims.
"""
import argparse,json,math,sys
p=argparse.ArgumentParser();p.add_argument('jsonl');a=p.parse_args()
seq={};gaps=[];waits=[];samples=[];switches=0;metadata=None;end=False
with open(a.jsonl) as f:
 for line_no,line in enumerate(f,1):
  e=json.loads(line)
  assert e['v']==1 and isinstance(e['ts_ns'],str), (line_no,'ABI')
  int(e['ts_ns']);key=(e['source'],e.get('cpu',-1));n=e['seq']
  if key in seq and n!=seq[key]+1:gaps.append({'line':line_no,'reason':'sequence','previous':seq[key],'seq':n})
  seq[key]=n
  if e['kind']=='gap':gaps.append(e)
  elif e['kind']=='udp_wait':waits.append(int(e['wait_ns']))
  elif e['kind']=='sample':samples.append(e)
  elif e['kind']=='sched_switch':switches+=1
  elif e['kind']=='run_start':metadata=e
  elif e['kind']=='run_end':
   end=True
   if e.get('lost_events',0) or e.get('sequence_missing',0) or e.get('window_overflow',0):gaps.append({'line':line_no,'reason':'terminal_loss_counters'})
assert metadata and end,'incomplete run'
waits.sort()
def q(f):return waits[math.ceil(len(waits)*f)-1] if waits else None
full=[e for e in samples if int(e['elapsed_ns'])>=900_000_000 and e.get('window_valid')]
result={'run_id':metadata['run_id'],'policy':metadata['policy'],'udp_observations':len(waits),'udp_wait_p50_ns':q(.5),'udp_wait_p99_ns':q(.99),'sched_switches':switches,'gap_count':len(gaps),'full_valid_windows':len(full),'complete':end,'telemetry_valid':not gaps,'note':'Quantiles include all recorded waits; acceptance must select matched warmup/measurement intervals explicitly.'}
print(json.dumps(result,indent=2))
if gaps:sys.exit(1)
