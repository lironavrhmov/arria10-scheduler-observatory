#!/usr/bin/env python3
"""Synthetic fixtures exercise helpers only; no operational model is written."""
import copy,math,unittest,pathlib,tempfile,subprocess,shutil
import train_model as t
class ModelTests(unittest.TestCase):
    def row(self):
        return dict(v=1,run_id='fixture',origin='board_calibration',window_valid=True,action=0,
                    action_start_ns='1000000000',window_end_ns='2500000000',window_elapsed_ns='1000000000',ts_ns='2600000000',
                    compute_window_end_ns='2400000000',compute_window_elapsed_ns='1000000000',features=[1]+[0]*8,latency_ns=100,throughput=1000,udp_wait_count=10)
    def test_provenance_rejects_synthetic(self):
        r=self.row();r['synthetic']=True
        with self.assertRaises(ValueError):t.validate_row(r)
        r=self.row();r['origin']='demo'
        with self.assertRaises(ValueError):t.validate_row(r)
    def test_window_rejection(self):
        for change in [dict(window_valid=False),dict(action_start_ns='2000000000'),dict(ts_ns='2000000000'),dict(ts_ns='5000000000'),dict(udp_wait_count=0),dict(throughput=0),dict(action=6),dict(compute_window_end_ns='1900000000')]:
            r=self.row();r.update(change)
            with self.assertRaises(ValueError):t.validate_row(r)
    def test_fit_known_linear_function(self):
        # Orthonormal design has exact ridge solution with known shrinkage.
        rows=[]
        truth=[(i+1)*100 for i in range(t.NF)]
        for i in range(t.NF):
            for _ in range(20):
                x=[0.0]*t.NF;x[i]=1;rows.append({'features':x,'latency_ns':truth[i]})
        got=t.fit(rows,'latency_ns')
        for actual,expected in zip(got,truth):self.assertAlmostEqual(actual,expected*20/(20+t.RIDGE),places=8)
    def test_entire_holdout_exclusion(self):
        rows=[]
        for a in range(t.NA):
            for i in range(12):
                r=self.row();r.update(run_id='fit',action=a,features=[1]+[(i+j)%5/5 for j in range(8)],latency_ns=100+a,throughput=1000+a);rows.append(r)
            r=self.row();r.update(run_id='holdout',action=a,latency_ns=1000000000,throughput=1);rows.append(r)
        models,validation,counts,train,test=t.train(rows,'holdout')
        self.assertEqual(counts,[12]*6);self.assertTrue(all(r['run_id']=='fit'for r in train));self.assertEqual(len(test),6)
        self.assertGreater(validation['latency_ns']['mae'],900000000)
        with self.assertRaises(ValueError):t.train(rows,'missing')
    def test_c_emission_preserves_coefficients(self):
        coeff=[[math.pi*(a+1)*(j+1)for j in range(t.NF)]for a in range(t.NA)]
        text=t.emit_header({'latency_ns':coeff,'throughput':coeff},'fixture-only')
        # Compare serialized doubles; not an installed/trained model artifact.
        serialized=text.split('static const double model_latency[NA][NF] = {')[1].split('};')[0]
        values=[float(x)for line in serialized.splitlines()if'{'in line for x in line.strip().strip('{},').split(',')]
        self.assertEqual(values,[x for row in coeff for x in row])
    def test_c_inference_parity(self):
        # Compile the actual selector against a temporary, labeled test header.
        # The operational model.h is never modified.
        latency=[[300+a*20]+[((a+j)%4-1)*30 for j in range(8)] for a in range(t.NA)]
        throughput=[[900+a*50]+[((a+j)%3-1)*20 for j in range(8)] for a in range(t.NA)]
        base=pathlib.Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix='fixture-inference-',dir=base) as td:
            td=pathlib.Path(td)
            for name in ('controller.c','json.h'):shutil.copy(base/name,td/name)
            (td/'model.h').write_text(t.emit_header({'latency_ns':latency,'throughput':throughput},'fixture-only-not-board-model'))
            (td/'parity.c').write_text('#define main hidden_controller_main\n#include "controller.c"\n#undef main\nint main(void){double x[NF],floor;while(scanf("%lf",&floor)==1){for(int j=0;j<NF;j++)if(scanf("%lf",&x[j])!=1)return 2;struct prediction p=choose(x,floor);printf("%d %d %.17g %.17g\\n",p.action,p.feasible,p.latency,p.throughput);}return 0;}\n')
            subprocess.run(['gcc','-O2','-Wall','-Wextra','-Werror',str(td/'parity.c'),'-o',str(td/'parity')],check=True,capture_output=True)
            cases=[(1000+i*10,[1]+[((i+j)%7)/7 for j in range(8)]) for i in range(20)]
            inp=''.join(' '.join(map(str,[floor]+x))+'\n'for floor,x in cases)
            output=subprocess.run([str(td/'parity')],input=inp,text=True,check=True,capture_output=True).stdout.splitlines()
            self.assertEqual(len(output),len(cases))
            for (floor,x),line in zip(cases,output):
                pred=[(sum(c*v for c,v in zip(latency[a],x)),sum(c*v for c,v in zip(throughput[a],x)))for a in range(t.NA)]
                eligible=[a for a in range(t.NA)if pred[a][1]>=floor]
                best=min(eligible,key=lambda a:pred[a][0])if eligible else max(range(t.NA),key=lambda a:pred[a][1])
                action,feasible,lat,tp=line.split()
                self.assertEqual(int(action),best);self.assertEqual(int(feasible),bool(eligible))
                self.assertTrue(math.isclose(float(lat),pred[best][0],rel_tol=1e-12));self.assertTrue(math.isclose(float(tp),pred[best][1],rel_tol=1e-12))
if __name__=='__main__':unittest.main()
