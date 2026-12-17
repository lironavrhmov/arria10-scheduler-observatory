import base64,copy,json,pathlib,struct,subprocess,sys,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'round2/scripts'))
from choice_wire import decode_choice_wire,FIELDS
class WireTest(unittest.TestCase):
 def envelope(self):
  b=bytearray(248);struct.pack_into('<Q',b,0,2**64-1)
  for f in FIELDS:struct.pack_into('<Q' if f['size']==8 else '<i',b,8+f['offset'],2**64-1 if f['size']==8 else -2147483648)
  struct.pack_into('<i',b,144,1)
  return dict(v=2,kind='choice_wire',wire_version=1,cpu=1,run_id='test',data=base64.b64encode(b).decode())
 def test_extremes(self):
  e=decode_choice_wire(self.envelope());self.assertEqual(e['seq'],2**64-1);self.assertEqual(e['ts_ns'],str(2**64-1));self.assertEqual(e['selected_tid'],-2147483648);self.assertEqual(len(e),47)
 def test_invalid(self):
  for key,value in [('wire_version',2),('wire_version',True),('cpu',0),('data','!'),('data',base64.b64encode(bytes(247)).decode())]:
   with self.subTest(key=key,value=value):
    e=self.envelope();e[key]=value
    with self.assertRaises(ValueError):decode_choice_wire(e)
 def test_c_exact(self):
  with tempfile.TemporaryDirectory(dir=ROOT/'round2/tests') as d:
   d=pathlib.Path(d);src=d/'test.c';exe=d/'test';src.write_text('''#include "choice_json.h"
#include "choice_wire.h"
#include <string.h>
int main(void){struct choice_event e;memset(&e,0xff,sizeof(e));e.data.cpu=1;char a[4096],b[1024];choice_json(a,sizeof(a),"test",&e);choice_wire(b,sizeof(b),"test",1,&e);fputs(a,stdout);fputs(b,stdout);return 0;}''');subprocess.run(['gcc','-O2','-Wall','-Wextra','-I'+str(ROOT/'round2/measurement'),str(src),'-o',str(exe)],check=True);a,b=subprocess.check_output([str(exe)],text=True).splitlines();self.assertEqual(json.loads(a),decode_choice_wire(json.loads(b)))
 def test_actual_roundtrip(self):
  source=ROOT/'round2/runs/v2_trace_smoke_periodic_02/collector.stdout.jsonl';n=0
  if not source.exists():self.skipTest('Private board recording is excluded from the source-only repository')
  with source.open() as stream:
   for line in stream:
    e=json.loads(line)
    if e.get('kind')!='scheduler_choice':continue
    b=bytearray(248);struct.pack_into('<Q',b,0,e['seq'])
    for f in FIELDS:struct.pack_into('<Q' if f['size']==8 else '<i',b,8+f['offset'],int(e[f['name']]))
    wire=dict(v=2,kind='choice_wire',wire_version=1,cpu=e['cpu'],run_id=e['run_id'],data=base64.b64encode(b).decode());self.assertEqual(e,decode_choice_wire(wire));n+=1
    if n==1000:break
  self.assertEqual(n,1000)
if __name__=='__main__':unittest.main()
