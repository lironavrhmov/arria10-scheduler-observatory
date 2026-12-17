#!/usr/bin/env python3
"""Check actual exported C heads/choices against serialized selected models.

No fitting, no final data, no board execution. The model training dataset supplies
selection feature vectors; optional deterministic mathematical edge cases only
check serialization and never support performance claims.
"""
import argparse,json,math,pathlib,subprocess,tempfile
import numpy as np
import train_models as train

def scalar(head,x,index):
    if head is None:return float('nan')
    x=np.asarray(x,dtype=np.float32).astype(np.float64)
    x[7:9]=0
    if head['kind']=='linear':v=sum(a*b for a,b in zip(head['coef'],x))
    else:
        v=head['bias']
        for tree in head['trees']:
            at=0
            while tree['feature'][at]>=0:
                at=tree['left'][at]if x[tree['feature'][at]]<=tree['threshold'][at]else tree['right'][at]
            v+=head['learning_rate']*tree['value'][at]
    return min(1,max(0,v))if index==3 else max(0,v)

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--models',required=True);p.add_argument('--dataset',required=True);p.add_argument('--out',required=True);args=p.parse_args()
    rows,fit,selection=train.load_dataset(args.dataset);cases=[r['features']for r in selection[:512]]
    base=pathlib.Path(__file__).resolve().parent;models=pathlib.Path(args.models).resolve();docs={k:json.loads((models/(k+'.json')).read_text())for k in ['linear','dt','gbt']}
    with tempfile.TemporaryDirectory(prefix='verify-real-export-',dir=base)as td:
        td=pathlib.Path(td)
        source='#include <stdio.h>\n#include '+json.dumps(str(base/'inference.h'))+'\n#include '+json.dumps(str(models/'model_bundle.h'))+'\nint main(void){double x[V2_NF];while(scanf("%lf",&x[0])==1){for(int j=1;j<V2_NF;j++)if(scanf("%lf",&x[j])!=1)return 2;const struct a10_model*m[]={&a10_linear,&a10_dt,&a10_gbt};for(int k=0;k<3;k++){for(int a=0;a<6;a++)for(int h=0;h<4;h++)printf("%.17g ",a10_predict_head(&m[k]->heads[a][h],x,h));for(int h=0;h<4;h++){struct a10_choice c=a10_choose(m[k],x,h,.95);printf("%d %d ",c.action,c.feasible);}}puts("");}return 0;}\n'
        (td/'verify.c').write_text(source)
        subprocess.run(['gcc','-O2','-Wall','-Wextra','-Werror','-Wno-misleading-indentation','-Wno-unused-function','-Wno-unused-const-variable',str(td/'verify.c'),'-o',str(td/'verify')],check=True,capture_output=True)
        output=subprocess.run([str(td/'verify')],input=''.join(' '.join(map(str,x))+'\n'for x in cases),text=True,check=True,capture_output=True).stdout.splitlines()
    if len(output)!=len(cases):raise ValueError('C output row count mismatch')
    maxerr=0;choices=0
    for x,line in zip(cases,output):
        vals=[float(v)for v in line.split()];at=0
        for kind in ['linear','dt','gbt']:
            pred=np.asarray([[scalar(head,x,h)for h,head in enumerate(action)]for action in docs[kind]['heads']])
            native=np.asarray(vals[at:at+24]).reshape(6,4);at+=24
            np.testing.assert_allclose(native,pred,rtol=1e-10,atol=1e-10,equal_nan=True)
            finite=np.isfinite(pred);maxerr=max(maxerr,float(np.max(np.abs(native[finite]-pred[finite])))if finite.any()else 0)
            for h in range(4):
                expected,feasible=train.choose(pred,h);actual,actualfeasible=int(vals[at]),int(vals[at+1]);at+=2
                if actual!=expected or actualfeasible!=feasible:raise ValueError(f'{kind} C/Python action mismatch')
                choices+=1
    summary={'v':2,'status':'passed','selection_feature_cases':len(cases),'head_predictions_compared':len(cases)*3*6*4,'action_choices_compared':choices,'maximum_absolute_prediction_difference':maxerr,'model_hashes':{k:d['manifest']['model_hash']for k,d in docs.items()},'final_data_read':False,'note':'native C serialization/parity verification, not Cortex-A9 performance evidence'}
    pathlib.Path(args.out).write_text(json.dumps(summary,indent=2)+'\n');print(json.dumps(summary))
if __name__=='__main__':main()
