#!/usr/bin/env python3
"""Emit a regression compiled from actual unified UI helpers and a labeled format fixture."""
import json
from pathlib import Path
base=Path(__file__).resolve().parent
html=(base/'index-v2.html').read_text()
script=html.split('<script>',1)[1].split('</script>',1)[0]
print('function syntaxCheckOnly(){\n'+script+'\n}')
required=['let events=','let round2Catalog=','const runMetadata=','const runPhaseMarkers=',
 'function rememberMetadata(','function currentMetadata(','function phaseState(',
 'function currentView(','function lastDecisionAt(','function connectionState(',
 'function fmt(','function pct(','function add(','function rememberPhase(',
 'function v2PhaseView(','function phaseAt(','function matchedPhaseBaseline(','function v2Window(',
 'function comparisonEligible(','function campaignExcluded(','function campaignLabel(','function savedReviewPrefix(','function controllerCosts(','function taskLabel(','function predictionText(','function modelName(','function v2Metrics(','function producerCoverage(','function canonicalPhaseRows(','function canonicalMatch(',
 'function medianValue(','function canonicalBaseline(']
for prefix in required:
 matches=[line for line in html.splitlines() if line.startswith(prefix)]
 if len(matches)!=1:raise SystemExit('Expected actual unified helper '+prefix)
 print(matches[0])
fixture=[json.loads(s) for s in (base.parent/'round2/tests/fixtures/v2-display.jsonl').read_text().splitlines()]
print('const fixture='+json.dumps(fixture)+';')
print(r'''
function assert(x,m){if(!x)throw new Error(m)}
for(const e of fixture)add(e);
const meta=currentMetadata();
let m=v2Metrics(events,meta,4000000000n,5);
assert(m.phase.phase_name==='sparse'&&m.phase.cycle_id===0,'Board phase identity must remain exact');
assert(modelName({policy:'fixed',settings:{action:2,model:null}},{model:'legacy'})==='Fixed action 2 · CPU 1ms','Fixed helper model must not become an AI claim');
assert(modelName({policy:'eevdf'},{model:'legacy'})==='EEVDF · no model','EEVDF never claims helper model');
const fixedCost=controllerCosts([{model_cpu_ns:0,controller_cpu_ns:691000,controller_interval_ns:'100000000'}]);assert(fixedCost.inferencePercent===0&&fixedCost.controllerPercent===.691,'Fixed zero inference must remain separate from positive whole-controller CPU');
const learnedCost=controllerCosts([{model_cpu_ns:3000,controller_cpu_ns:30000,controller_interval_ns:'100000000'}]);assert(learnedCost.inferencePercent===.003&&learnedCost.controllerPercent===.03,'Adaptive inference CPU uses explicit interval independently of controller cost');
assert(controllerCosts([{controller_interval_ns:'100000000'}]).inferencePercent===null,'Missing inference CPU stays unavailable');
assert(taskLabel('cpu0')==='CPU worker 1'&&taskLabel('cpu1')==='CPU worker 2'&&taskLabel('custom')==='custom','Worker role labels must not imply physical-core affinity or alter raw names');
assert(predictionText({policy:'fixed'},{objective:'legacy',predicted_objective:12}).startsWith('Not applicable'),'Fixed helper objective is not an AI prediction');
assert(predictionText({settings:{policy:'eevdf'}},{objective:'legacy'}).startsWith('Not applicable'),'EEVDF has no model prediction');
assert(m.waitN===1&&m.processingN===1&&m.wallP99===2&&m.cpuP99===1.5,'Processing wall/CPU are raw sampled timings, separate from wake wait');
assert(m.periodicWaitP99===3&&m.periodicWaitN===1&&m.responseP99===100&&m.jobN===1,'Periodic scheduler wake and release-to-finish must be separate');
const carryJob={...fixture.find(e=>e.kind==='periodic_job'),ts_ns:'1150000000',release_ns:'900000000',finish_ns:'1150000000',missed:true};
let carryMetrics=v2Metrics([...events,carryJob],meta,4000000000n,5);
assert(carryMetrics.finishedJobN===2&&carryMetrics.carryInN===1&&carryMetrics.finishedMisses===1&&carryMetrics.jobN===1,'Carry-in finishes/misses remain visible outside whole-job subset');
assert(m.computeRate===null&&m.memoryMBps===null,'A producer interval crossing the phase guard must not be invented as valid');
const sampled={...fixture.at(-1),ts_ns:'4000000000',workload_ts_ns:'3900000000',workload_elapsed_ns:'1000000000'};
add(sampled);m=v2Metrics(events,meta,4000000000n,5);
assert(m.computeRate===30000&&m.memoryMBps===100,'Logical memory and compute use the producer interval');
assert(m.firstN===1&&m.firstAgeP99===0.1,'Receipt-to-first-use comes from actual first_use selections');
assert(!matchedPhaseBaseline(meta,m.phase).valid,'Missing measured baseline must stay missing');
const baseline={settings_sha256:'SYNTHETIC',profile_sha256:'P',mixture:'memory',phases:{sparse:{compute_units_per_s:32000}},source_run_ids:['b1','b2']};
const keyed={...meta,profile_sha256:'P',eevdf_phase_baseline:baseline};
assert(matchedPhaseBaseline(keyed,m.phase).value===32000,'Explicit matched baseline is displayable');
assert(!matchedPhaseBaseline({...keyed,mixture:'periodic'},m.phase).valid,'Wrong mixture baseline cannot match');
const original=fixture.find(e=>e.kind==='scheduler_choice');
const retained={...original,ts_ns:'3700000000',selection_id:'2',decision_id:'9',slice_decision_id:'5',origin:4,slice_origin:1,fresh_slice:0,first_use:0,changed_queue:1,changed_slice:0};
add(retained);m=v2Metrics(events,meta,4000000000n,5);
assert(retained.slice_decision_id==='5'&&retained.decision_id==='9'&&m.retainedN===1,'A preserved quantum must retain its older slice generation/origin');
assert(m.bothReadyN===2&&m.bothWaitingN===2&&m.bothReadyChanges===1,'Both-runnable and both-waiting eligibility use explicit counts');
const proposal={...fixture.find(e=>e.kind==='model_decision'),ts_ns:'3800000000',decision_id:'10',kernel_accepted:true,fallback_reason:'invalid_or_stale_metrics'};add(proposal);
m=v2Metrics(events,meta,4000000000n,5);assert(m.backupUses===0,'An ACK/fallback proposal does not prove a backup was actually used');
add({...retained,ts_ns:'3900000000',selection_id:'3',origin:5,decision_used:1});m=v2Metrics(events,meta,4000000000n,5);assert(m.backupUses===1,'Actual kernel origin/use flags count backup service');
assert(phaseAt('no-metadata',4000000000n)===null,'No invented phase without a board marker');
const settings={policy:'eevdf',model:'none',mixture:'memory',profile_sha256:'P',locked_settings_sha256:'L',split:'final'};
const phase={phase_settings_sha256:'PH',valid:true,compute_units_per_s:32000,udp_wake_p99_ns:5000};
const catalog=[{run_id:'b1',settings,summary:{status:'completed',integrity:{valid:true},matched_settings_sha256:'L',phases:[phase]}},{run_id:'b2',settings,summary:{status:'completed',integrity:{valid:true},matched_settings_sha256:'L',phases:[{...phase,compute_units_per_s:34000}]}},{run_id:'dt1',settings:{...settings,policy:'adaptive',model:'dt'},summary:{status:'completed',integrity:{valid:true},matched_settings_sha256:'L',phases:[phase]}}];
const rows=canonicalPhaseRows(catalog);assert(canonicalBaseline(rows[2],rows).value===33000,'Baseline median must average the two middle independent rates');assert(canonicalBaseline(rows[2],rows).n===2,'Canonical baseline keeps independent run count');
assert(!canonicalBaseline({...rows[2],settings:{...rows[2].settings,split:'fit'}},rows),'Fit and final splits cannot be mixed for baseline matching');
assert(producerCoverage({producer_coverage_fraction:0,producer_elapsed_ns:'0'})==='producer coverage 0.0% · retained 0.000s','Zero producer coverage remains explicitly zero');
assert(producerCoverage({producer_coverage_fraction:null}).includes('coverage unavailable'),'Missing coverage is not zero');
assert(producerCoverage({producer_coverage_fraction:.35,producer_elapsed_ns:'1000000000'}).includes('35.0%'),'Low coverage remains visible without invented failure');
assert(producerCoverage({producer_coverage_fraction:.884,producer_elapsed_ns:'5304000000'}).includes('88.4% · retained 5.304s'),'Coverage and complete producer elapsed remain explicit');
const aborted={...catalog[0],summary:{...catalog[0].summary,aborted_campaign:true,not_training:true,not_acceptance:true,aborted_campaign_reason:'perf buffer loss'}};
const abortRows=canonicalPhaseRows([aborted]);assert(!abortRows[0].valid&&campaignLabel(aborted).includes('ABORTED CAMPAIGN'),'Aborted campaign is visible and ineligible even if its phase is valid');
assert(canonicalBaseline(rows[2],canonicalPhaseRows([aborted,catalog[1]])).n===1,'Excluded campaign cannot contribute a baseline');
const fitCatalog=catalog.map(e=>({...e,settings:{...e.settings,split:'fit'},summary:{...e.summary,not_acceptance:true,not_training:false}}));
fitCatalog[2].settings.policy='fixed';fitCatalog[2].settings.model=null;const fitRows=canonicalPhaseRows(fitCatalog);assert(fitRows.every(r=>r.valid)&&canonicalBaseline(fitRows[2],fitRows).value===33000,'Valid fit EEVDF and fixed/model calibration retain matched ratio despite not_acceptance');
assert(!canonicalBaseline(rows[2],fitRows),'Final baseline cannot use fit data');
const superseded={...fitCatalog[0],summary:{...fitCatalog[0].summary,not_training:true,not_acceptance:true,superseded_by:'replacement_run'}};assert(!canonicalPhaseRows([superseded])[0].valid&&campaignLabel(superseded).includes('SUPERSEDED'),'Superseded calibration is reviewable but excluded from model/comparison data');
round2Catalog=[aborted];assert(savedReviewPrefix('b1').includes('ABORTED CAMPAIGN'),'Historical review banner must show aborted status');
assert(!matchedPhaseBaseline({...keyed,eevdf_phase_baseline:{...baseline,source_run_ids:['b1']}},m.phase).valid,'Embedded baseline with a known aborted source is invalid');round2Catalog=[];
for(let i=0;i<60005;i++)add({run_id:meta.run_id,kind:'sched_switch',ts_ns:String(4000000001n+BigInt(i)),cpu:1,prev_tid:101,next_tid:102});
assert(events.length<=60000&&!events.some(e=>e.kind==='run_start'),'Unified buffer must stay bounded and fixture must evict original metadata');
assert(currentMetadata()===meta&&phaseAt(meta.run_id,4000000000n).phase_name==='sparse','Run and phase metadata survive event-ring truncation');
const drain={...fixture.find(e=>e.kind==='phase'),phase_index:1,cycle_id:1,phase_name:'drain',ts_ns:'5000000000',guard_ns:'0'};add(drain);assert(currentView().phase==='Drain'&&currentView().anchorNs===4900000000n,'V2 measured end uses actual next/drain board marker minus preceding guard');assert(phaseAt(meta.run_id,currentView().anchorNs).phase_name==='sparse','Measured final view selects the offered phase before drain');const timer=globalThis.setTimeout;globalThis.setTimeout=()=>0;add({v:2,run_id:meta.run_id,kind:'run_end',ts_ns:'6000000000'});globalThis.setTimeout=timer;assert(currentView().phase==='Run complete'&&currentView().anchorNs===4900000000n&&currentView(true).anchorNs===6000000000n,'V2 completion preserves measured versus raw final view without invented global cutoffs');
console.log('PASS: unified v1/v2 script compiles; phase guards, exact metrics, retained quantum, actual use versus ACK, missing metadata/baseline, split matching and bounded cached state');
''')
