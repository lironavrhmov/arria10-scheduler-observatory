#!/usr/bin/env python3
"""Labeled synthetic tests; temporary models never become operational artifacts."""
import hashlib,importlib,json,math,pathlib,subprocess,tempfile,unittest
import numpy as np
import train_models as t
class ModelsTest(unittest.TestCase):
 def rows(self):
  rng=np.random.default_rng(913);rows=[]
  for split,count in [('fit',36),('selection',12)]:
   for a in range(6):
    for i in range(count):
     x=rng.random(22).tolist();x[0]=1
     wake=i%3!=0;process=i%4!=0;periodic=i%5!=0
     targets=[.1+.02*a+.1*x[1]if wake else None,.9+.02*a+.03*x[2],.2+.01*a+.05*x[3]if process else None,.02*x[4]if periodic else None]
     rows.append(dict(v=2,label_version=t.LABEL_VERSION,origin='actual_board_constant_action',synthetic=True,run_id=f'{split}_a{a}',split=split,mixture='base',profile_id=split+'_profile',repetition=1,cycle_id=0,phase_index=i%3,baseline_run_id=split+'_eevdf',action=a,features=x,features_available_ns='1000000000',udp_window_start_ns='1100000000',udp_window_end_ns='2100000000',compute_window_start_ns='1100000000',compute_window_end_ns='2100000000',window_valid=True,targets=targets,target_mask=[wake,True,process,periodic],target_weights=[1]*4,udp_wait_count=100 if wake else 0,baseline_wake_p99_ms=.5,baseline_processing_wall_p99_ms=.5,objective_head=0))
  return rows
 def test_final_and_synthetic_rejected(self):
  with tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).parent)as td:
   p=pathlib.Path(td)/'rows.jsonl';rows=self.rows();p.write_text('\n'.join(json.dumps(r)for r in rows))
   with self.assertRaises(ValueError):t.load_dataset(p)
   for r in rows:r.pop('synthetic');r['split']='final'
   p.write_text('\n'.join(json.dumps(r)for r in rows))
   with self.assertRaises(ValueError):t.load_dataset(p)
 def test_old_arrival_label_version_rejected(self):
  rows=self.rows()
  for r in rows:r.pop('synthetic')
  rows[0].pop('label_version')
  with tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).parent)as td:
   p=pathlib.Path(td)/'rows.jsonl';p.write_text('\n'.join(json.dumps(r)for r in rows))
   with self.assertRaisesRegex(ValueError,'raw board-completion label version required'):t.load_dataset(p)
 def test_missing_heads_and_all_window_compute(self):
  rows=self.rows();fit=[r for r in rows if r['split']=='fit'];models,counts=t.fit_candidate('linear',{'alpha':.1},fit)
  self.assertEqual([v[1]for v in counts],[36]*6);self.assertEqual([v[0]for v in counts],[24]*6)
  self.assertTrue(all(m[1]is not None for m in models));self.assertEqual(sum(not r['target_mask'][0]for r in fit),72)
 def test_c_export_parity(self):
  rows=self.rows();fit=[r for r in rows if r['split']=='fit'];selection=[r for r in rows if r['split']=='selection'];base=pathlib.Path(__file__).resolve().parent
  with tempfile.TemporaryDirectory(prefix='fixture-v2-',dir=base)as td:
   td=pathlib.Path(td);objects={}
   for kind,params in [('linear',{'alpha':.1}),('dt',{'max_depth':3,'min_samples_leaf':4}),('gbt',{'n_estimators':8,'max_depth':2,'learning_rate':.1,'min_samples_leaf':4})]:
    models,counts=t.fit_candidate(kind,params,fit);objects[kind]=models;payload={'kind':kind,'heads':t.model_dict(models,kind)};manifest={'model_hash':'fixture-only-'+kind};t.export_model(kind,payload,manifest,td)
   (td/'all.h').write_text('#include "linear.h"\n#include "dt.h"\n#include "gbt.h"\n')
   source='#include <stdio.h>\n#include '+json.dumps(str(base/'inference.h'))+'\n#include "all.h"\nint main(void){double x[V2_NF];while(scanf("%lf",&x[0])==1){for(int j=1;j<V2_NF;j++)if(scanf("%lf",&x[j])!=1)return 2;const struct a10_model*m[]={&a10_linear,&a10_dt,&a10_gbt};for(int k=0;k<3;k++)for(int a=0;a<6;a++)for(int h=0;h<4;h++)printf("%.17g ",a10_predict_head(&m[k]->heads[a][h],x,h));puts("");}return 0;}\n'
   (td/'parity.c').write_text(source);subprocess.run(['gcc','-O2','-Wall','-Wextra','-Werror','-Wno-misleading-indentation','-Wno-unused-function','-Wno-unused-const-variable',str(td/'parity.c'),'-o',str(td/'parity')],check=True,capture_output=True)
   x=[r['features']for r in selection];out=subprocess.run([str(td/'parity')],input=''.join(' '.join(map(str,v))+'\n'for v in x),text=True,check=True,capture_output=True).stdout.splitlines()
   expected=np.concatenate([t.predict(objects[k],x).reshape(len(x),-1)for k in ['linear','dt','gbt']],axis=1)
   actual=np.asarray([[float(v)for v in line.split()]for line in out]);np.testing.assert_allclose(actual,expected,rtol=1e-11,atol=1e-11,equal_nan=True)
 def test_dataset_causality_rejected(self):
  rows=self.rows()
  for r in rows:r.pop('synthetic')
  rows[0]['features_available_ns']='1200000000'
  with tempfile.TemporaryDirectory(dir=pathlib.Path(__file__).parent)as td:
   p=pathlib.Path(td)/'rows.jsonl';p.write_text('\n'.join(json.dumps(r)for r in rows))
   with self.assertRaises(ValueError):t.load_dataset(p)
if __name__=='__main__':unittest.main()
