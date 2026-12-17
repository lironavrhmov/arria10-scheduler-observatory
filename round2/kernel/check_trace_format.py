#!/usr/bin/env python3
"""Validate captured board tracefs scheduler_choice/format against frozen ABI.
This reads a file already captured by the board-owning integrator; never SSHs.
"""
import argparse,hashlib,json,re,sys
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument('format_file',type=Path)
p.add_argument('--layout',type=Path,default=Path(__file__).with_name('trace-layout.json'))
a=p.parse_args();raw=a.format_file.read_bytes();text=raw.decode();layout=json.loads(a.layout.read_text())
observed={}
pattern=r'field:([^;]+);\s*offset:(\d+);\s*size:(\d+);\s*signed:(\d+);'
for decl,off,size,signed in re.findall(pattern,text):
 name=re.search(r'([A-Za-z_][A-Za-z_0-9]*)(?:\[[^\]]*\])?$',decl.strip())
 if name:observed[name.group(1)]={'offset':int(off),'size':int(size),'signed':bool(int(signed))}
expected=layout['fields']+[
 {'name':'common_type','offset':0,'size':2,'signed':False},
 {'name':'common_flags','offset':2,'size':1,'signed':False},
 {'name':'common_preempt_count','offset':3,'size':1,'signed':False},
 {'name':'common_pid','offset':4,'size':4,'signed':True}]
errors=[]
if not re.search(r'^name:\s*scheduler_choice\s*$',text,re.M):errors.append('Wrong or absent trace event name')
for e in expected:
 got=observed.get(e['name'])
 want={k:e[k] for k in ['offset','size','signed']}
 if got!=want:errors.append({'field':e['name'],'expected':want,'observed':got})
extra=sorted(set(observed)-{x['name'] for x in expected})
if extra:errors.append({'unexpected_fields':extra})
size=max((v['offset']+v['size'] for v in observed.values()),default=0)
if size!=layout['entry_size']:errors.append({'entry_size_expected':layout['entry_size'],'observed':size})
result={'kind':'trace_format_validation','schema_version':2,'event':layout['event'],
        'format_file':str(a.format_file),'format_sha256':hashlib.sha256(raw).hexdigest(),
        'entry_size':size,'all_fields_match':not errors,'field_count':len(observed),'errors':errors}
print(json.dumps(result,indent=2));sys.exit(bool(errors))
