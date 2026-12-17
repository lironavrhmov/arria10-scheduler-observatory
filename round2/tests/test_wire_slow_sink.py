"""Synthetic pipe backpressure; not evidence of board perf-ring capacity."""
import pathlib,subprocess,tempfile,time,json,sys
ROOT=pathlib.Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'round2/scripts'))
from choice_wire import decode_choice_wire
with tempfile.TemporaryDirectory(dir=ROOT/'round2/tests') as d:
 d=pathlib.Path(d);src=d/'test.c';exe=d/'test';src.write_text('#include "choice_wire.h"\nint main(void){struct choice_event e={0};e.data.cpu=1;char b[1024];for(int i=1;i<=25000;i++){e.seq=i;e.data.selection_id=i;int n=choice_wire(b,sizeof(b),"slow",1,&e);if(n<0||n>=sizeof(b)||fwrite(b,1,n,stdout)!=n)return 1;}return fflush(stdout)!=0;}');subprocess.run(['gcc','-O2','-I'+str(ROOT/'round2/measurement'),str(src),'-o',str(exe)],check=True);proc=subprocess.Popen([str(exe)],stdout=subprocess.PIPE,text=True);time.sleep(.25);count=0
 for line in proc.stdout:
  e=decode_choice_wire(json.loads(line));count+=1;assert e['seq']==count and e['selection_id']==str(count)
  if count%1000==0:time.sleep(.005)
 proc.stdout.close();assert proc.wait(timeout=3)==0 and count==25000
p=ROOT/'round2/evidence/capture3-ready.json';r=json.loads(p.read_text());r['tests']['slow_sink_exact_sequence_records']=count;p.write_text(json.dumps(r,indent=2)+'\n');print('PASS 25000 decoded records through stalled pipe; exact sequence')
