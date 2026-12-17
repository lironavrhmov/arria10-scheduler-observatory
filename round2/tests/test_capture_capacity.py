#!/usr/bin/env python3
"""Native SYNTHETIC formatting/backpressure test; not ARM loss-free validation."""
import json,pathlib,subprocess,tempfile,time
ROOT=pathlib.Path(__file__).resolve().parents[2]
with tempfile.TemporaryDirectory(prefix='SYNTHETIC_CAPTURE_',dir=ROOT/'round2/tests') as name:
 directory=pathlib.Path(name);binary=directory/'test-choice-json';subprocess.run(['gcc','-O2','-Wall','-Wextra','-Werror',str(ROOT/'round2/tests/test_choice_json.c'),'-o',str(binary)],capture_output=True,text=True,check=True)
 one=[]
 for mode in ('old','new'):
  r=subprocess.run([str(binary),'1',mode],capture_output=True,text=True,check=True);one.append(json.loads(r.stdout))
 assert one[0]==one[1] and len(one[1])==47 and one[1]['selected_queue']==-2147483525 and one[1]['ts_ns']=='18446744073709551492'
 trials=[]
 for mode in ('old','new'):
  with (directory/'sink.jsonl').open('w') as sink:r=subprocess.run([str(binary),'100000',mode],stdout=sink,stderr=subprocess.PIPE,text=True,check=True)
  trials.append(json.loads(r.stderr))
 # Force pipe backpressure before reading, then verify every event and field survives.
 proc=subprocess.Popen([str(binary),'25000','new'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=65536);time.sleep(.25);last=0;start=time.monotonic()
 for line in proc.stdout:
  row=json.loads(line);last+=1;assert row['seq']==last and row['selection_id']==str(last) and len(row)==47
  if last%1000==0:time.sleep(.005)
 stderr=proc.stderr.read();assert proc.wait(timeout=3)==0 and last==25000
 report={'kind':'SYNTHETIC_native_choice_formatter','schema_field_count':47,'extreme_signed_unsigned_roundtrip':True,'small_buffer_overflow_detected':True,'slow_sink_events_verified':last,'slow_sink_initial_stall_seconds':.25,'native_benchmarks':trials,'new_old_cpu_ratio':trials[1]['cpu_ns']/trials[0]['cpu_ns'],'perf_pages_per_cpu_map':1024,'assumed_board_page_bytes':4096,'max_two_maps_two_cpus_ring_bytes':1024*4096*2*2,'limitations':['Native formatter test and forced stdout backpressure preserve all JSON fields/sequences; this does not prove ARM perf-buffer loss-free collection.','Larger rings absorb transient stalls only. Sustained formatter/SSH throughput below production still causes explicitly reported gaps.','Root must run long IO250us ARM stress and repeat overhead with this new collector hash before restarting corpus.']}
 (ROOT/'round2/evidence/capture-capacity-native.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report))
