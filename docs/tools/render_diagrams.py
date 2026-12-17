#!/usr/bin/env python3
"""Generate editable, self-contained README illustrations; no measured data invented."""
from pathlib import Path
from html import escape
OUT=Path(__file__).resolve().parents[1]/'assets';OUT.mkdir(exist_ok=True)
BG='#0b1424';PANEL='#142239';INK='#ecf3ff';MUTED='#a5b7d1';CYAN='#55d9ed';ORANGE='#ffb765';GREEN='#79dfb3'
def start(w,h,title,desc):
 return [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" role="img" aria-labelledby="title desc"><title id="title">{escape(title)}</title><desc id="desc">{escape(desc)}</desc><defs><marker id="arrow" markerWidth="9" markerHeight="9" refX="7" refY="4" orient="auto"><path d="M0 0 L8 4 L0 8" fill="{CYAN}"/></marker></defs><rect width="{w}" height="{h}" rx="22" fill="{BG}"/>']
def txt(s,x,y,text,size=18,color=INK,weight=400):s.append(f'<text x="{x}" y="{y}" fill="{color}" font-family="DejaVu Sans,Arial,sans-serif" font-size="{size}" font-weight="{weight}">{escape(text)}</text>')
def box(s,x,y,w,h,title,lines=(),accent=CYAN):
 s.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{PANEL}" stroke="#2a405f"/><rect x="{x}" y="{y+14}" width="4" height="{h-28}" rx="2" fill="{accent}"/>');txt(s,x+20,y+31,title,19,INK,650)
 for i,line in enumerate(lines):txt(s,x+20,y+60+24*i,line,15,MUTED)
def arrow(s,x1,y1,x2,y2,color=CYAN,dash=False):s.append(f'<path d="M{x1} {y1} L{x2} {y2}" stroke="{color}" stroke-width="2.5" fill="none" marker-end="url(#arrow)"'+(' stroke-dasharray="7 5"' if dash else '')+'/>')
def save(name,s):s.append('</svg>');(OUT/name).write_text('\n'.join(s)+'\n')
s=start(1200,330,'Scheduler Observatory','An experimental adaptive Linux scheduler for Intel Arria 10 ARMv7 with real board telemetry.')
txt(s,48,50,'SYSTEMS RESEARCH  /  INTEL ARRIA 10',14,CYAN,650);txt(s,48,112,'Scheduler Observatory',44,INK,750);txt(s,48,154,'Local AI decisions. Kernel scheduling. Visible execution.',20,MUTED)
for x,a,b,c in [(48,'TARGET','Lower UDP p99',CYAN),(340,'CONSTRAINT','Retain ≥95% compute',ORANGE),(650,'EVIDENCE','54 final board trials',GREEN)]:
 txt(s,x,225,a,12,c,700);txt(s,x,254,b,22,INK,600)
s.append(f'<rect x="989" y="72" width="145" height="145" rx="18" fill="{PANEL}" stroke="{CYAN}" stroke-width="2"/>')
for i in range(6):
 y=88+i*22;s.append(f'<path d="M973 {y} h16 M1134 {y} h16" stroke="{CYAN}" stroke-width="3"/>')
txt(s,1012,120,'ARMv7',22,CYAN,700);txt(s,1006,151,'Cortex-A9',17,INK);txt(s,1013,180,'Linux 6.12',14,MUTED)
txt(s,48,302,'Research prototype • tested on hardware • mixed performance outcomes reported',14,MUTED);save('project-overview.svg',s)
s=start(1200,690,'System architecture','Board tasks compete on CPU 1. The local model and collector run on CPU 0. Ethernet carries telemetry to the PC dashboard.')
txt(s,36,45,'01  /  FROM MODEL DECISION TO OBSERVED EXECUTION',23,INK,700)
s.append('<rect x="26" y="76" width="805" height="535" rx="18" fill="none" stroke="#304a6b" stroke-width="2"/>');txt(s,47,106,'ARRIA 10 BOARD',14,CYAN,700)
box(s,48,128,355,156,'CPU 1 · experiment core',['CPU workers + UDP receiver','Optional periodic task + memory scan','All experiment threads share this core'])
box(s,443,128,365,156,'CPU 0 · local controller',['Causal features → small model','Fixed / original / linear / DT / GBT','Queue preference + time slice + TTL'],ORANGE)
box(s,48,350,355,142,'Kernel scheduler',['Two Round Robin queues','Actual selection + quantum accounting','Age guard + stale-decision default'])
box(s,443,350,365,142,'eBPF + choice telemetry',['Wake → CPU latency + sched_switch','Committed choices and source IDs','Loss detection + board-clock times'])
arrow(s,225,284,225,350);arrow(s,403,419,443,419)
arrow(s,626,350,626,284);txt(s,647,324,'features',13,CYAN)
s.append(f'<path d="M443 237 H422 V385 H403" stroke="{ORANGE}" stroke-width="2.5" fill="none" marker-end="url(#arrow)"/>');txt(s,439,310,'decision',13,ORANGE)
box(s,865,198,305,215,'PC · Dashboard',['Runner and Ethernet relay','Live timeline + decision tracks','Queues, latency and throughput','Saved runs and comparisons'])
arrow(s,808,463,848,463);s.append(f'<path d="M848 463 V306 H865" stroke="{CYAN}" stroke-width="2.5" fill="none" marker-end="url(#arrow)"/>');txt(s,873,460,'Ethernet telemetry',13,CYAN)
txt(s,49,548,'Control stays on the board. The PC observes and records the experiment.',16,MUTED)
txt(s,36,651,'A model proposal is not proof of execution: acknowledgement, selection and context switch are measured separately.',15,MUTED);save('system-architecture.svg',s)
s=start(1200,530,'Two-queue scheduling policy','CPU and I/O tasks have separate Round Robin queues. Model preference, age and stale-decision guards guide actual selection.')
txt(s,36,48,'02  /  TWO QUEUES, ONE SHARED CPU',23,INK,700)
for y,title,labels,color in [(102,'CPU queue',['CPU A','CPU B','Memory*'],CYAN),(246,'I/O queue',['UDP','Periodic*','…'],ORANGE)]:
 txt(s,50,y+20,title,19,color,650)
 for i,label in enumerate(labels):
  x=50+i*153;box(s,x,y+42,139,69,label,[],color)
 txt(s,52,y+135,'Round Robin · slice expires → tail; block → leave; wake → re-enter',13,MUTED)
arrow(s,503,178,728,238);arrow(s,503,322,728,263)
box(s,745,180,390,145,'Next task + bounded quantum',['Prefer CPU or I/O','250 µs / 1 ms / 4 ms','Running task may retain its allocation'])
box(s,745,350,390,105,'Independent safeguards',['20 ms age rule · TTL default','Periodic fair-class service reserve'],GREEN)
txt(s,50,445,'* Optional tasks depend on workload mixture.',14,MUTED)
txt(s,50,484,'Decisions choose a preference; kernel state, guards and remaining quantum determine the committed result.',14,MUTED);save('two-queue-policy.svg',s)
s=start(1200,495,'Experiment design','Fit and selection are separate from final evaluation. Six policies and three workloads each have three independent repetitions.')
txt(s,36,48,'03  /  TRAIN FIRST. EVALUATE ON HELD-OUT WORKLOADS.',23,INK,700)
box(s,40,91,320,133,'171 calibration trials',['Fit → train coefficients / trees','Selection → parameters + fixed rule','Whole-run data splits'],CYAN)
arrow(s,360,158,427,158)
box(s,443,91,305,133,'Freeze before final tests',['Model headers + fixed actions','Workload, binaries and provenance','No final-data tuning'],ORANGE)
arrow(s,748,158,815,158)
box(s,831,91,329,133,'54 accepted final trials',['6 policies × 3 mixtures × 3 repeats','Same core affinity + measurement','486 phase/cycle results'],GREEN)
txt(s,42,278,'ONE FINAL RUN · 3 CYCLES · 8 SECONDS PER PHASE',14,MUTED,650)
phases=[('BURST',ORANGE),('CONTINUOUS',CYAN),('SPARSE',GREEN)]
for cyc in range(3):
 for j,(label,col) in enumerate(phases):
  x=42+(cyc*3+j)*124;s.append(f'<rect x="{x}" y="301" width="116" height="55" rx="8" fill="{PANEL}" stroke="{col}"/>');txt(s,x+8,333,label,10,col,650)
 txt(s,42+cyc*372,383,'Cycle '+str(cyc+1),13,MUTED)
txt(s,42,432,'Metric: UDP wake-to-run p99, subject to compute throughput ≥95% of matched EEVDF.',17,INK,600)
txt(s,42,464,'Three cycles in one run are not three independent trials. Missing wake samples remain unavailable.',14,MUTED);save('experiment-design.svg',s)
print('generated 4 SVG illustrations')
