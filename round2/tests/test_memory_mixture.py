#!/usr/bin/env python3
"""Native real-main memory mixture check, SYNTHETIC evidence only."""
import json,os,pathlib,subprocess,tempfile
ROOT=pathlib.Path(__file__).resolve().parents[2]
with tempfile.TemporaryDirectory(prefix='SYNTHETIC_MEMORY_',dir=ROOT/'round2/tests') as name:
 directory=pathlib.Path(name);binary=directory/'test-memory-mixture'
 subprocess.run(['gcc','-O2','-Wall','-Wextra','-Wno-misleading-indentation',str(ROOT/'round2/tests/test_memory_mixture.c'),'-pthread','-o',str(binary)],check=True,capture_output=True,text=True)
 env=os.environ.copy();env['A10_TEST_DIR']=str(directory/'state')
 result=subprocess.run([str(binary),'--run-id','SYNTHETIC_memory','--mixture','memory','--seconds','1','--memory-mb','1'],env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=8,check=True)
 final=json.loads((directory/'state/workload.json').read_text());registry=final['registry'];assert len(registry)==5 and len({r['tid'] for r in registry})==5
 assert {r['name']:r['queue'] for r in registry}=={'cpu0':0,'cpu1':0,'udp':1,'periodic':1,'memory':0}
 assert final['periodic_completed']>0 and final['memory_bytes']>0 and final['user_event_lost']==0
 rows=[json.loads(l) for l in result.stdout.splitlines()];jobs=[e for e in rows if e['kind']=='periodic_job'];assert len(jobs)==final['periodic_completed']
 start=int(final['start_ns'])
 for index,job in enumerate(jobs):
  assert job['release_id']==index and int(job['release_ns'])==start+(index+1)*10000000
  assert int(job['deadline_ns'])==int(job['release_ns'])+3000000 and int(job['release_ns'])<=int(job['first_user_ns'])<=int(job['finish_ns'])
 report={'kind':'SYNTHETIC_native_memory_mixture','operational_source_modified':False,'operational_binary_modified':False,'registry_roles':{r['name']:r['queue'] for r in registry},'periodic_jobs':len(jobs),'memory_bytes':final['memory_bytes'],'release_sequence_verified':True,'deadline_fields_verified':True,'user_event_lost':final['user_event_lost'],'caveat':'Native resource adapters bypass affinity and redirect files/ports; actual board affinity requires separate smoke evidence.'}
 (ROOT/'round2/evidence/native-memory-mixture-check.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
