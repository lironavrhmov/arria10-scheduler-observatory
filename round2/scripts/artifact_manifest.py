#!/usr/bin/env python3
"""Build-time input fingerprints and immutable, verified experiment deployment copies."""
import argparse,hashlib,json,pathlib,shutil
ROOT=pathlib.Path(__file__).resolve().parents[2]
GROUPS={'measurement':{'sources':['round2/measurement/'+n for n in ['workload.c','collector.c','trace.bpf.c','telemetry.h','choice.h','choice_json.h','choice_wire.h','build.sh']], 'outputs':['round2/measurement/bin/'+n for n in ['workload-v2','collector-v2','trace-v2.bpf.o']]},'control':{'sources':['round2/control/'+n for n in ['controller.c','features.h','inference.h','json.h','build.sh']]+['round2/models/legacy_model.h','round2/models/model_bundle.h'],'outputs':['round2/control/controller']}}
def digest(data):return hashlib.sha256(data).hexdigest()
def record(path,root=ROOT):
 data=(root/path).read_bytes();return {'path':path,'sha256':digest(data),'size':len(data)}
def signature(value):return digest(json.dumps(value,sort_keys=True,separators=(',',':')).encode())
def source_paths(group,root=ROOT):
 paths=list(GROUPS[group]['sources'])
 if group=='control':
  paths.extend(p for p in ('round2/models/linear.h','round2/models/dt.h','round2/models/gbt.h') if (root/p).exists())
 return paths
def build(group,phase,root=ROOT):
 spec=GROUPS[group];folder=root/('round2/measurement' if group=='measurement' else 'round2/control');pending=folder/'build-inputs.pending.json';out=folder/'build-manifest.json';sources=[record(p,root) for p in source_paths(group,root)]
 if phase=='begin':
  cache=root/'round2/artifacts/build-sources'/signature(sources)
  for r in sources:
   data=(root/r['path']).read_bytes()
   if digest(data)!=r['sha256']:raise RuntimeError('source changed during capture '+r['path'])
   destination=cache/r['path'];destination.parent.mkdir(parents=True,exist_ok=True)
   if destination.exists():
    if digest(destination.read_bytes())!=r['sha256']:raise RuntimeError('corrupt source cache '+str(destination))
   else:destination.write_bytes(data);destination.chmod(0o444)
  pending.write_text(json.dumps(sources,indent=2)+'\n');return
 before=json.loads(pending.read_text())
 if before!=sources:raise RuntimeError('source changed while compiling '+group)
 outputs=[record(p,root) for p in spec['outputs']];manifest={'schema_version':1,'group':group,'sources':sources,'outputs':outputs,'source_snapshot_sha256':signature(sources),'toolchain':'existing Yocto ARMv7 hard-float; exact build command in source snapshot build.sh'};manifest['manifest_sha256']=signature(manifest);out.write_text(json.dumps(manifest,indent=2)+'\n');pending.unlink()
def freeze(root=ROOT):
 manifests=[];artifacts=[];sources=[]
 for group in GROUPS:
  path=root/('round2/measurement' if group=='measurement' else 'round2/control')/'build-manifest.json';manifest=json.loads(path.read_text());expected=manifest.pop('manifest_sha256')
  if signature(manifest)!=expected:raise RuntimeError('corrupt build manifest '+str(path))
  manifest['manifest_sha256']=expected
  for r in manifest['outputs']:
   if record(r['path'],root)!=r:raise RuntimeError('binary differs from build manifest '+r['path'])
   artifacts.append(r)
  sources.extend(manifest['sources']);manifests.append(manifest)
 snapshot=signature(sources);bundle=signature(artifacts);folder=root/'round2/artifacts/deploy'/bundle;folder.mkdir(parents=True,exist_ok=True)
 for r in artifacts:
  destination=folder/pathlib.Path(r['path']).name;data=(root/r['path']).read_bytes()
  if digest(data)!=r['sha256']:raise RuntimeError('artifact changed during freeze '+r['path'])
  if destination.exists():
   if digest(destination.read_bytes())!=r['sha256']:raise RuntimeError('corrupt immutable artifact '+str(destination))
  else:destination.write_bytes(data);destination.chmod(0o555)
 source_dir=folder/'source';source_dir.mkdir(exist_ok=True)
 for manifest in manifests:
  cache=root/'round2/artifacts/build-sources'/manifest['source_snapshot_sha256']
  for r in manifest['sources']:
   data=(cache/r['path']).read_bytes()
   if digest(data)!=r['sha256']:raise RuntimeError('corrupt build-time source '+r['path'])
   destination=source_dir/r['path'];destination.parent.mkdir(parents=True,exist_ok=True)
   if not destination.exists():destination.write_bytes(data);destination.chmod(0o444)
   elif digest(destination.read_bytes())!=r['sha256']:raise RuntimeError('corrupt deployment source '+r['path'])
 result={'schema_version':1,'deployment_bundle_sha256':bundle,'source_snapshot_sha256':snapshot,'artifacts':artifacts,'build_manifests':manifests,'immutable_directory':str(folder),'remote_verification':None}
 (folder/'provenance.json').write_text(json.dumps(result,indent=2)+'\n');return result,[folder/pathlib.Path(r['path']).name for r in artifacts]
def main():
 p=argparse.ArgumentParser();p.add_argument('phase',choices=['begin','finish']);p.add_argument('--group',choices=GROUPS,required=True);a=p.parse_args();build(a.group,a.phase)
if __name__=='__main__':main()
