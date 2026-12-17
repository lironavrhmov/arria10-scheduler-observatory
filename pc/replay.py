#!/usr/bin/env python3
"""Replay a saved JSONL journal, explicitly marked REPLAY and using a new run ID."""
import argparse
import json
import sys
import time

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('journal')
p.add_argument('--speed', type=float, default=1)
a = p.parse_args()
if a.speed <= 0:
    p.error('--speed must be positive')
last = None
new_id = 'replay-' + str(time.time_ns())
with open(a.journal) as f:
    for line in f:
        e = json.loads(line)
        if e.get('_transport', {}).get('status') == 'late_or_duplicate':
            continue
        t = int(e['ts_ns'])
        if last is not None and t >= last:
            time.sleep(min((t-last)/1e9/a.speed, 10))
        last = t
        e['original_run_id'] = e['run_id']
        e['run_id'] = new_id
        e['replay'] = True
        if e.get('source') == 'dashboard':
            # Original transport gaps remain evidence, independent of replay receiver.
            e['source'] = 'recorded-dashboard'
        print(json.dumps(e), flush=True)
