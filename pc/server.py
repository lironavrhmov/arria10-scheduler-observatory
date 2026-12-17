#!/usr/bin/env python3
"""Local-only UI by default. Telemetry arrives as board-clock JSONL, never mock by default."""
import argparse
import collections
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
from round2_ui import V2_KINDS, validate_v2, canonical_runs

MAX_LINE = 1024 * 1024
KINDS = {'run_start', 'sample', 'sched_switch', 'udp_wait', 'model_decision', 'gap', 'run_end', 'heartbeat', 'kernel_state', 'controller_start', 'training_observation', 'model_benchmark'} | V2_KINDS

def quantile(values, q):
    if not values:
        return None
    values = sorted(values)
    return values[max(0, math.ceil(q * len(values)) - 1)]

def summarize(path):
    result = {'run_id': path.stem, 'policy': None, 'settings': {}, 'wait_samples': 0,
              'p50_us': None, 'p99_us': None, 'compute_units': 0, 'compute_seconds': 0,
              'compute_units_per_sec': None, 'model_cpu_ns': 0, 'controller_cpu_ns': 0,
              'controller_seconds': 0, 'controller_cpu_percent': None,
              'gaps': 0, 'complete': False, 'demo': False, 'records': 0}
    records = []
    with path.open() as f:
        for line in f:
            try:
                e = json.loads(line)
                result['records'] += 1
                if e.get('_transport', {}).get('status') != 'late_or_duplicate':
                    records.append(e)
            except (ValueError, TypeError):
                result['gaps'] += 1
    metadata = next((e for e in records if e.get('kind') == 'run_start'), {})
    start_ns = int(metadata.get('measurement_start_ns', 0))
    end_ns = int(metadata.get('measurement_end_ns', 2**64-1))
    result['measurement_start_ns'] = str(start_ns) if start_ns else None
    result['measurement_end_ns'] = str(end_ns) if end_ns != 2**64-1 else None
    def selected(e):
        return start_ns <= int(e['ts_ns']) <= end_ns
    waits = []
    for e in records:
        try:
            k = e.get('kind')
            result['run_id'] = e.get('run_id', result['run_id'])
            if k == 'run_start':
                result['policy'] = e.get('policy')
                result['settings'] = e.get('settings', e.get('config', {}))
                result['demo'] = bool(e.get('demo') or e.get('synthetic'))
                result['metadata'] = e
            elif k == 'udp_wait' and selected(e):
                waits.append(int(e['wait_ns']) / 1000)
            elif k == 'sample':
                duration = int(e.get('workload_elapsed_ns', e.get('elapsed_ns', 0)))
                sample_end = int(e.get('workload_ts_ns', e['ts_ns']))
                # Exclude boundary-straddling samples instead of inventing a partial count.
                if duration > 0 and sample_end - duration >= start_ns and sample_end <= end_ns:
                    result['compute_units'] += int(e.get('compute_units', 0))
                    result['compute_seconds'] += duration / 1e9
            elif k == 'model_decision' and selected(e):
                interval = int(e.get('controller_interval_ns', 0))
                if int(e['ts_ns']) - interval >= start_ns:
                    result['model_cpu_ns'] += int(e.get('model_cpu_ns', 0))
                    result['controller_cpu_ns'] += int(e.get('controller_cpu_ns', e.get('model_cpu_ns', 0)))
                    result['controller_seconds'] += interval / 1e9
            elif k == 'gap':
                result['gaps'] += 1
            elif k == 'run_end':
                result['complete'] = True
        except (ValueError, TypeError, KeyError):
            result['gaps'] += 1
    result['wait_samples'] = len(waits)
    result['p50_us'] = quantile(waits, .5)
    result['p99_us'] = quantile(waits, .99)
    if result['compute_seconds']:
        result['compute_units_per_sec'] = result['compute_units'] / result['compute_seconds']
    if result['controller_seconds']:
        result['controller_cpu_percent'] = result['controller_cpu_ns'] / (result['controller_seconds'] * 1e9) * 100
    result['acceptance_eligible_policy'] = result['policy'] in ('eevdf', 'fixed', 'adaptive')
    return result

class Hub:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.events = collections.deque(maxlen=60000)
        self.clients = set()
        self.sequences = {}
        self.last_receive = None
        self.current_run = None
        self.epoch = str(time.time_ns())
        self.errors = 0
        self.streams = 0
        self.server_seq = 0
        self.completed = set()
        self.ends = {}
        self.starts = {}
        self.phases = {}
        self.latest_choices = {}
        self.last_selections = {}
        # Existing journals are immutable to this process: force a fresh run ID.
        self.existing_ids = {p.stem for p in self.directory.glob('*.jsonl')}

    @staticmethod
    def validate(e):
        if not isinstance(e, dict) or e.get('v') not in (1, 2):
            raise ValueError('telemetry requires v=1 or v=2')
        if not isinstance(e.get('run_id'), str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', e['run_id']) or e['run_id'] in ('.', '..'):
            raise ValueError('invalid run_id')
        if not isinstance(e.get('source'), str) or not e['source'] or len(e['source']) > 100:
            raise ValueError('invalid source')
        if type(e.get('seq')) is not int or e['seq'] < 0:
            raise ValueError('seq must be a nonnegative integer')
        if not isinstance(e.get('ts_ns'), str) or not e['ts_ns'].isdigit():
            raise ValueError('ts_ns must be a decimal string')
        if int(e['ts_ns']) > 2**64 - 1:
            raise ValueError('ts_ns outside uint64')
        if e.get('kind') not in KINDS:
            raise ValueError('unknown kind')
        if e.get('kind') in V2_KINDS and e['v'] != 2:
            raise ValueError('v2 event kind requires v=2')
        if e['v'] == 2:
            validate_v2(e)
        if 'cpu' in e and (type(e['cpu']) is not int or e['cpu'] < 0):
            raise ValueError('cpu must be nonnegative integer')
        if e['kind'] == 'udp_wait' and (not isinstance(e.get('wait_ns'), str) or not e['wait_ns'].isdigit()):
            raise ValueError('wait_ns must be decimal string')
        for name in ('compute_units', 'elapsed_ns', 'model_cpu_ns'):
            if name in e:
                try:
                    if int(e[name]) < 0:
                        raise ValueError()
                except (ValueError, TypeError):
                    raise ValueError(name + ' must be nonnegative')

    def _emit(self, e):
        self.events.append(e)
        if e['kind'] == 'run_start':
            self.starts[e['run_id']] = e
        if e['kind'] == 'run_end':
            self.completed.add(e['run_id'])
            self.ends[e['run_id']] = e
        if e['kind'] == 'phase':
            phases = self.phases.setdefault(e['run_id'], [])
            phases.append(e)
            if len(phases) > 512:
                del phases[:-512]
        if e['kind'] == 'scheduler_choice':
            self.latest_choices[(e['run_id'], e.get('cpu', -1))] = e
        path = self.directory / (e['run_id'] + '.jsonl')
        # One append per event; files are readable while the run is live.
        with path.open('a') as f:
            f.write(json.dumps(e, separators=(',', ':')) + '\n')
        if e['kind'] == 'run_start':
            (self.directory / (e['run_id'] + '.config.json')).write_text(json.dumps(e, indent=2) + '\n')
        for client in list(self.clients):
            try:
                client.put_nowait(e)
            except queue.Full:
                # A slow browser must reconnect and receive a fresh snapshot.
                self.clients.remove(client)
                while True:
                    try:
                        client.get_nowait()
                    except queue.Empty:
                        break
                client.put_nowait(None)

    def ingest(self, e):
        self.validate(e)
        e = dict(e)
        with self.lock:
            if e['run_id'] in self.existing_ids:
                raise ValueError('run_id already exists from an earlier server session; use a new run_id')
            self.last_receive = time.time()
            if self.current_run != e['run_id']:
                self.current_run = e['run_id']
                self.events.clear()
            e['_received_wall_ns'] = str(time.time_ns())
            key = (e['run_id'], e['source'], e.get('cpu', -1))
            last = self.sequences.get(key)
            if last is not None and e['seq'] <= last:
                e['_transport'] = {'status': 'late_or_duplicate', 'last_seq': last}
                # Keep the raw arrival in the journal, but do not corrupt live metrics.
                with (self.directory / (e['run_id'] + '.jsonl')).open('a') as f:
                    f.write(json.dumps(e, separators=(',', ':')) + '\n')
                return False
            if last is not None and e['seq'] != last + 1:
                self.server_seq += 1
                self._emit({'v': 1, 'run_id': e['run_id'], 'source': 'dashboard', 'seq': self.server_seq,
                            'ts_ns': e['ts_ns'], 'kind': 'gap', 'reason': 'sequence_loss',
                            'affected_source': e['source'], 'affected_cpu': e.get('cpu'),
                            'missing_from': last + 1, 'missing_to': e['seq'] - 1,
                            '_received_wall_ns': e['_received_wall_ns']})
            self.sequences[key] = e['seq']
            if e['kind'] == 'scheduler_choice':
                selection_key = (e['run_id'], e.get('cpu', -1))
                previous = self.last_selections.get(selection_key)
                selection = int(e['selection_id'])
                if previous is not None and selection != previous + 1:
                    self.server_seq += 1
                    self._emit({'v': 2, 'run_id': e['run_id'], 'source': 'dashboard',
                        'seq': self.server_seq, 'ts_ns': e['ts_ns'], 'kind': 'gap',
                        'reason': 'scheduler_selection_sequence', 'previous_selection_id': str(previous),
                        'selection_id': str(selection), 'affected_cpu': e.get('cpu')})
                self.last_selections[selection_key] = selection
            self._emit(e)
            return True

    def status(self):
        with self.lock:
            age = None if self.last_receive is None else time.time() - self.last_receive
            return {'run_id': self.current_run, 'age_seconds': age,
                    'connected': age is not None and age < 3 and self.streams > 0,
                    'streams': self.streams, 'errors': self.errors, 'epoch': self.epoch}

    def stream(self, file):
        with self.lock:
            self.streams += 1
        try:
            for raw in file:
                if len(raw) > MAX_LINE:
                    with self.lock:
                        self.errors += 1
                    continue
                try:
                    e = json.loads(raw)
                    self.ingest(e)
                except (ValueError, TypeError) as error:
                    with self.lock:
                        self.errors += 1
                    print('telemetry rejected: ' + str(error), file=sys.stderr)
        finally:
            with self.lock:
                self.streams -= 1
                if self.current_run and self.current_run not in self.completed:
                    self.server_seq += 1
                    ts = self.events[-1]['ts_ns'] if self.events else '0'
                    self._emit({'v': 1, 'run_id': self.current_run, 'source': 'dashboard', 'seq': self.server_seq,
                                'kind': 'gap', 'ts_ns': ts, 'reason': 'transport_disconnected',
                                '_received_wall_ns': str(time.time_ns())})

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, value, status=200):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        route = self.path.split('?', 1)[0]
        if route == '/api/status':
            self.send_json(self.server.hub.status())
        elif route == '/api/round2/runs':
            self.send_json(canonical_runs(getattr(self.server, 'round2_runs', Path(__file__).resolve().parent.parent / 'round2' / 'runs')))
        elif route == '/api/round2/events':
            run_id = parse_qs(urlsplit(self.path).query).get('run_id', [''])[0]
            root = Path(getattr(self.server, 'round2_runs', Path(__file__).resolve().parent.parent / 'round2' / 'runs')).resolve()
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', run_id) or run_id in ('.', '..'):
                self.send_json({'error': 'invalid run_id'}, 400)
                return
            directory = root / run_id
            path = directory / 'events.jsonl'
            if directory.is_symlink() or path.is_symlink() or not path.is_file() or path.resolve().parent.parent != root:
                self.send_json({'error': 'saved events unavailable'}, 404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'application/x-ndjson')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(path.stat().st_size))
            self.end_headers()
            try:
                with path.open('rb') as stream:
                    while True:
                        chunk = stream.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass
        elif route == '/api/runs':
            legacy=[]
            for path in sorted(self.server.hub.directory.glob('*.jsonl')):
                with path.open() as stream:
                    first=stream.readline()
                try:
                    if json.loads(first).get('v') == 2:
                        continue
                except (ValueError, TypeError):
                    pass
                legacy.append(summarize(path))
            self.send_json(legacy)
        elif route == '/events':
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Cache-Control', 'no-cache')
            self.send_header('Connection', 'keep-alive')
            self.end_headers()
            client = queue.Queue(maxsize=10000)
            hub = self.server.hub
            with hub.lock:
                snapshot = list(hub.events)
                phases = hub.phases.get(hub.current_run, [])
                known = {(e.get('cycle_id'),e.get('phase_index'),e.get('ts_ns')) for e in snapshot if e.get('kind') == 'phase'}
                snapshot = [p for p in phases if (p.get('cycle_id'),p.get('phase_index'),p.get('ts_ns')) not in known] + snapshot
                ending = hub.ends.get(hub.current_run)
                if ending and not any(e.get('kind') == 'run_end' for e in snapshot):
                    snapshot.insert(0, ending)
                if snapshot and not any(e['kind'] == 'run_start' for e in snapshot):
                    start = hub.starts.get(hub.current_run)
                    if start:
                        snapshot.insert(0, start)
                    snapshot.insert(1 if start else 0, {'v': 1, 'run_id': hub.current_run,
                        'source': 'dashboard', 'seq': 0, 'kind': 'gap',
                        'ts_ns': snapshot[1 if start else 0]['ts_ns'],
                        'reason': 'browser_snapshot_truncated_full_run_is_saved'})
                hub.clients.add(client)
            try:
                self.wfile.write(('event: snapshot\ndata: ' + json.dumps(snapshot) + '\n\n').encode())
                self.wfile.flush()
                while True:
                    try:
                        e = client.get(timeout=1)
                        if e is None:
                            break
                        body = 'event: telemetry\ndata: ' + json.dumps(e) + '\n\n'
                    except queue.Empty:
                        body = ': heartbeat\n\n'
                    self.wfile.write(body.encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            finally:
                with hub.lock:
                    hub.clients.discard(client)
                self.close_connection = True
        elif route == '/v1':
            body = Path(__file__).with_name('index.html').read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif route == '/':
            body = Path(__file__).with_name('index-v2.html').read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_json({'error': 'not found'}, 404)

class IngestHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.server.hub.stream(self.rfile)

class IngestServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bind', default='127.0.0.1', help='HTTP UI bind address')
    parser.add_argument('--port', default=8080, type=int)
    parser.add_argument('--runs', default=str(Path(__file__).with_name('runs')))
    parser.add_argument('--round2-runs', default=str(Path(__file__).resolve().parent.parent / 'round2' / 'runs'))
    parser.add_argument('--stdin', action='store_true', help='ingest board JSONL from stdin, e.g. SSH pipe')
    parser.add_argument('--tcp-bind', default='127.0.0.1')
    parser.add_argument('--tcp-port', type=int, help='enable newline JSON TCP receiver')
    args = parser.parse_args()
    hub = Hub(args.runs)
    if args.stdin:
        threading.Thread(target=hub.stream, args=(sys.stdin.buffer,), daemon=True).start()
    tcp = None
    if args.tcp_port:
        tcp = IngestServer((args.tcp_bind, args.tcp_port), IngestHandler)
        tcp.hub = hub
        threading.Thread(target=tcp.serve_forever, daemon=True).start()
    server = ThreadingHTTPServer((args.bind, args.port), Handler)
    server.daemon_threads = True
    server.hub = hub
    server.round2_runs = args.round2_runs
    print('Dashboard http://%s:%d ; journals=%s' % (args.bind, args.port, args.runs), file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        if tcp:
            tcp.shutdown()
            tcp.server_close()

if __name__ == '__main__':
    main()
