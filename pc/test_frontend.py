#!/usr/bin/env python3
"""Emit a pure JavaScript regression using the ACTUAL inline app state/functions.
Run via `python3 test_frontend.py | node` where a JS runtime is available.
The parent agent can also execute the emitted script in its JS tool; no app dependency.
"""
from pathlib import Path
html = Path(__file__).with_name('index.html').read_text()
lines = html.splitlines()
required = ['let events=', 'const runMetadata=', 'function rememberMetadata(', 'function currentMetadata(', 'function phaseState(', 'function currentView(', 'function lastDecisionAt(', 'function connectionState(', 'function fmt(', 'function add(']
code = []
for prefix in required:
    matches = [line for line in lines if line.startswith(prefix)]
    if len(matches) != 1:
        raise SystemExit('Expected one actual app declaration: ' + prefix)
    code.append(matches[0])
print('function runs(){}')
print('\n'.join(code))
print(r'''
function assert(condition, message){if(!condition)throw new Error(message)}
const meta={v:1,run_id:'regression-fixed',kind:'run_start',policy:'fixed',ts_ns:'9007199254740993000',experiment_cpu:1,cpu_tids:[401,402],udp_tid:403,settings:{workers:2}};
add(meta);
for(let i=0;i<60005;i++)add({run_id:meta.run_id,kind:'sched_switch',ts_ns:String(BigInt(meta.ts_ns)+BigInt(i+1)),prev_tid:401,next_tid:403,cpu:1});
assert(events.length===60000,'Rendering ring must remain bounded');
assert(!events.some(e=>e.kind==='run_start'),'Fixture must actually evict run_start');
assert(currentMetadata()===meta,'Metadata must survive real add() ring truncation');
assert(currentMetadata().policy==='fixed'&&currentMetadata().cpu_tids[1]===402&&currentMetadata().udp_tid===403,'Policy and exact task IDs must persist');
assert(currentMetadata().ts_ns===meta.ts_ns,'Board origin must remain exact and stable');
// SSE reconnect resets the display buffer, not the independent metadata cache.
events=[];latest=null;
add({run_id:meta.run_id,kind:'sample',ts_ns:'9007199254800993000'});
assert(currentMetadata()===meta,'Same-run SSE snapshot without start must retain metadata');
// A different run must never inherit prior-run identity.
add({run_id:'regression-new',kind:'sample',ts_ns:'1'});
assert(currentMetadata()===undefined,'New run must not borrow previous metadata');
const next={...meta,run_id:'regression-new',policy:'adaptive',cpu_tids:[501,502],udp_tid:503};
rememberMetadata(next);
assert(currentMetadata().policy==='adaptive'&&currentMetadata().udp_tid===503,'Snapshot starts object can seed new metadata');

// Phase and completion are driven by board metadata, never arrival wall time.
const phaseMeta={...next,run_id:'phase-regression',measurement_start_ns:'10000000000',measurement_end_ns:'70000000000',ts_ns:'5000000000'};
add(phaseMeta);
assert(currentView().phase==='Warmup','Before declared start is warmup');
add({run_id:phaseMeta.run_id,kind:'sample',ts_ns:'30000000000'});
assert(currentView().phase==='Measurement','Inside cutoffs is measurement');
add({run_id:phaseMeta.run_id,kind:'model_decision',ts_ns:'69999000000',fallback_reason:'none'});
const drainDecision={run_id:phaseMeta.run_id,kind:'model_decision',ts_ns:'74000000000',fallback_reason:'invalid_or_stale_metrics_fixed'};
add(drainDecision);
assert(currentView().phase==='Drain'&&currentView().anchorNs===70000000000n,'Drain must be explicit and default view capped at measurement end');
assert(lastDecisionAt(events,currentView().anchorNs).fallback_reason==='none','Measured view must not display teardown model fallback');
assert(connectionState({run_id:phaseMeta.run_id,streams:0,connected:false,age_seconds:3},currentView(),true).style==='offline','Disconnected before run_end must remain an alarm');
// Suppress only the run_end UI timer in this pure function regression.
const originalTimer=globalThis.setTimeout;globalThis.setTimeout=()=>0;
add({run_id:phaseMeta.run_id,kind:'run_end',ts_ns:'75000000000'});globalThis.setTimeout=originalTimer;
assert(currentView().phase==='Run complete'&&currentView().anchorNs===70000000000n,'Clean completion anchors rolling cards/timeline at measurement end');
assert(currentView(true).anchorNs===75000000000n,'Raw warmup/drain toggle restores actual final timestamp');
events=[];latest=null;add(drainDecision);
assert(currentView().phase==='Run complete','Completion must survive display-buffer reset');
const clean=connectionState({run_id:phaseMeta.run_id,streams:0,connected:false,age_seconds:307},currentView(),true);
assert(clean.text==='Run complete · no active telemetry stream'&&clean.style==='live','Clean end must not be reported as disconnected/stale');
console.log('PASS: actual frontend long-run metadata, clock origin, reconnect, phases, completion anchor, measured last decision and disconnect distinction');

''')
