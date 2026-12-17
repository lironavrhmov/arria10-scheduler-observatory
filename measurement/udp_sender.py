#!/usr/bin/env python3
"""Deterministic UDP burst schedule, executed in project container over Ethernet.
Sender monotonic timestamps are NOT board timestamps and must never be merged as such.
"""
import argparse,json,socket,struct,time
p=argparse.ArgumentParser()
p.add_argument('--host',default='192.168.100.51');p.add_argument('--port',type=int,default=9000)
p.add_argument('--seconds',type=float,default=60);p.add_argument('--rate',type=int,default=1000)
p.add_argument('--burst',type=int,default=10);p.add_argument('--bytes',type=int,default=64)
a=p.parse_args()
if not (a.rate>0 and a.burst>0 and 4<=a.bytes<=1400 and a.seconds>0):p.error('invalid load settings')
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
start=time.monotonic_ns();end=start+int(a.seconds*1e9);period=a.burst*1_000_000_000//a.rate
seq=0;deadline=start;late=0;max_late=0;errors=0
while deadline<end:
    now=time.monotonic_ns()
    if now<deadline:time.sleep((deadline-now)/1e9)
    behind=max(0,time.monotonic_ns()-deadline)
    if behind>period:late+=1
    max_late=max(max_late,behind)
    for _ in range(a.burst):
        payload=struct.pack('!I',seq & 0xffffffff)+bytes(a.bytes-4)
        try:s.sendto(payload,(a.host,a.port))
        except OSError:errors+=1
        seq+=1
    deadline+=period
s.close()
print(json.dumps({'clock':'sender_CLOCK_MONOTONIC','host':a.host,'port':a.port,'rate':a.rate,'burst':a.burst,'bytes':a.bytes,'sent':seq,'errors':errors,'elapsed_ns':str(time.monotonic_ns()-start),'late_bursts':late,'max_lateness_ns':str(max_late)}))
