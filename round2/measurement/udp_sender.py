#!/usr/bin/env python3
"""Phased offered load. Board acknowledges markers using its own monotonic clock."""
import argparse,hashlib,json,pathlib,socket,struct,time
MAGIC=0xa10e0002
p=argparse.ArgumentParser();p.add_argument('--host',default='192.168.100.51');p.add_argument('--port',type=int,default=9000);p.add_argument('--control-port',type=int,default=9001);p.add_argument('--profile',type=pathlib.Path,required=True);p.add_argument('--cycles',type=int);p.add_argument('--drain-seconds',type=float,default=2);p.add_argument('--report',type=pathlib.Path);p.add_argument('--start-delay',type=float,default=0)
a=p.parse_args();blob=a.profile.read_bytes();profile=json.loads(blob);phases=profile['phases'];cycles=a.cycles or profile.get('cycles',2)
if cycles<1 or not phases or cycles*len(phases)>128:raise SystemExit('invalid cycle/phase settings')
for phase in phases:
 if phase['rate']<=0 or phase['burst']<1 or not 0<=phase['work_iterations']<=10000000 or phase['seconds']<=0:raise SystemExit('invalid phase')
sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);control=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);control.settimeout(.5)
seq=0;index=0;reports=[];errors=0

def marker(index,cycle,phase):
 text=f"A10V2 {index} {cycle} {phase['name']} {phase['rate']} {phase['burst']} {phase['work_iterations']} {int(phase['seconds']*1000)} {phase.get('guard_ms',100)}".encode()
 for attempt in range(3):
  t=time.monotonic_ns();control.sendto(text,(a.host,a.control_port))
  try:
   while True:
    data,_=control.recvfrom(2048);ack=json.loads(data)
    if ack['phase_index']==index:return ack,time.monotonic_ns()-t
  except (socket.timeout,ValueError,KeyError):pass
 raise RuntimeError('board phase marker acknowledgement missing')
try:
 if a.start_delay>0:time.sleep(a.start_delay)
 for cycle in range(cycles):
  for phase in phases:
   ack,rtt=marker(index,cycle,phase);start=time.monotonic_ns();end=start+int(phase['seconds']*1e9);period=phase['burst']*1_000_000_000//phase['rate'];deadline=start;sent=0;late=0;max_late=0
   if period<1:raise RuntimeError('invalid offered period')
   while deadline<end:
    now=time.monotonic_ns()
    if now<deadline:time.sleep((deadline-now)/1e9)
    delay=max(0,time.monotonic_ns()-deadline);max_late=max(max_late,delay)
    if delay>period:late+=1
    for _ in range(phase['burst']):
     packet=struct.pack('!IIIII',MAGIC,seq&0xffffffff,index,cycle,phase['work_iterations'])+bytes(44)
     try:sock.sendto(packet,(a.host,a.port));sent+=1
     except OSError:errors+=1
     seq+=1
    deadline+=period
   # Keep the next marker at the requested phase boundary, not at last-burst time.
   remaining=end-time.monotonic_ns()
   if remaining>0:time.sleep(remaining/1e9)
   reports.append(dict(phase,phase_index=index,cycle_id=cycle,board_marker_ns=ack['board_ts_ns'],marker_rtt_ns=str(rtt),sent=sent,sender_errors=errors,late_bursts=late,max_lateness_ns=str(max_late),sender_elapsed_ns=str(time.monotonic_ns()-start)))
   index+=1
 ack,rtt=marker(index,cycles,dict(name='drain',rate=0,burst=0,work_iterations=0,seconds=a.drain_seconds,guard_ms=0));time.sleep(a.drain_seconds)
 result={'schema_version':2,'profile':profile.get('name'),'profile_sha256':hashlib.sha256(blob).hexdigest(),'clock':'sender_CLOCK_MONOTONIC (board markers separately acknowledged)','phases':reports,'total_sent':seq,'errors':errors,'drain_marker_ns':ack['board_ts_ns'],'drain_seconds':a.drain_seconds}
 if a.report:a.report.write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps(result),flush=True)
finally:sock.close();control.close()
