import io
import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
import urllib.request
from server import Hub, Handler, ThreadingHTTPServer, IngestServer, IngestHandler, summarize


def event(seq, kind='sample', source='collector', cpu=None, **fields):
    e = dict(v=1, run_id='board-fixture', source=source, seq=seq,
             ts_ns=str(2**60 + seq * 1000000), kind=kind, **fields)
    if cpu is not None:
        e['cpu'] = cpu
    return e

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.hub = Hub(self.tmp.name)
    def tearDown(self):
        self.tmp.cleanup()
    def test_sequences_and_exact_metrics(self):
        h = self.hub
        h.ingest(event(0, 'run_start', policy='eevdf', settings={'cpu': 1, 'load': 2}, demo=True))
        h.ingest(event(1, 'udp_wait', wait_ns='1000'))
        h.ingest(event(2, 'udp_wait', wait_ns='99000'))
        h.ingest(event(3, 'sample', compute_units=100, elapsed_ns='1000000000'))
        h.ingest(event(5, 'run_end'))
        self.assertFalse(h.ingest(event(4, 'sample', compute_units=9999)))
        r = summarize(Path(self.tmp.name) / 'board-fixture.jsonl')
        self.assertEqual(r['p50_us'], 1)
        self.assertEqual(r['p99_us'], 99)
        self.assertEqual(r['gaps'], 1)
        self.assertEqual(r['compute_units_per_sec'], 100)
        self.assertEqual(r['wait_samples'], 2)
        self.assertTrue(r['demo'] and r['complete'])
        self.assertEqual((Path(self.tmp.name) / 'board-fixture.config.json').exists(), True)
    def test_source_cpu_sequence_independence(self):
        for source, cpu in [('bpf', 0), ('bpf', 1), ('model', None)]:
            self.hub.ingest(event(0, source=source, cpu=cpu))
            self.hub.ingest(event(1, source=source, cpu=cpu))
        self.assertEqual(sum(e['kind'] == 'gap' for e in self.hub.events), 0)
    def test_validation_and_existing_journal(self):
        for change in [{'run_id':'../bad'}, {'ts_ns':2**60}, {'seq':-1}, {'cpu':-1}]:
            e = event(0)
            e.update(change)
            with self.assertRaises(ValueError):
                self.hub.ingest(e)
        self.hub.ingest(event(0))
        new = Hub(self.tmp.name)
        with self.assertRaisesRegex(ValueError, 'already exists'):
            new.ingest(event(0))
    def test_disconnect_is_gap_unless_clean_end(self):
        self.hub.stream(io.BytesIO((json.dumps(event(0))+'\n').encode()))
        self.assertEqual(self.hub.events[-1]['reason'], 'transport_disconnected')
        clean = Hub(Path(self.tmp.name) / 'clean')
        clean.stream(io.BytesIO((json.dumps(event(0,'run_end'))+'\n').encode()))
        self.assertEqual(clean.events[-1]['kind'], 'run_end')
    def test_measurement_cutoff_and_workload_clock(self):
        h = self.hub
        base = 2**60
        h.ingest(event(0, 'run_start', policy='adaptive',
                       measurement_start_ns=str(base+10_000_000),
                       measurement_end_ns=str(base+30_000_000)))
        h.ingest(event(1, 'udp_wait', wait_ns='9999999'))
        e = event(2, 'udp_wait', wait_ns='2000'); e['ts_ns']=str(base+20_000_000); h.ingest(e)
        e = event(3, 'sample', compute_units=100, elapsed_ns='999000000',
                  workload_ts_ns=str(base+25_000_000), workload_elapsed_ns='10000000'); h.ingest(e)
        e = event(4, 'sample', compute_units=999, workload_ts_ns=str(base+35_000_000), workload_elapsed_ns='10000000'); h.ingest(e)
        e = event(5, 'model_decision', model_cpu_ns=100, controller_cpu_ns=1000,
                  controller_interval_ns='10000000'); e['ts_ns']=str(base+25_000_000); h.ingest(e)
        for seq, kind in enumerate(['controller_start','training_observation','model_benchmark'], 6):
            h.ingest(event(seq, kind, source='controller'))
        r = summarize(Path(self.tmp.name)/'board-fixture.jsonl')
        self.assertEqual(r['wait_samples'],1)
        self.assertEqual(r['p99_us'],2)
        self.assertEqual(r['compute_units_per_sec'],10000)
        self.assertEqual(r['controller_cpu_percent'],.01)
        self.assertTrue(r['acceptance_eligible_policy'])

    def test_real_tcp_ingestion_http_and_sse(self):
        tcp = IngestServer(('127.0.0.1',0), IngestHandler)
        tcp.hub = self.hub
        http = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        http.daemon_threads = True
        http.hub = self.hub
        for server in [tcp,http]:
            threading.Thread(target=server.serve_forever, daemon=True).start()
        url = 'http://127.0.0.1:'+str(http.server_port)
        try:
            with socket.create_connection(tcp.server_address) as board:
                with urllib.request.urlopen(url+'/events',timeout=3) as sse:
                    self.assertEqual(sse.readline(),b'event: snapshot\n')
                    self.assertEqual(sse.readline(),b'data: []\n')
                    self.assertEqual(sse.readline(),b'\n')
                    e = event(0,'run_start',policy='fixed',demo=True)
                    board.sendall((json.dumps(e)+'\n').encode())
                    line = sse.readline()
                    while line.startswith(b':') or line == b'\n':
                        line = sse.readline()
                    self.assertEqual(line,b'event: telemetry\n')
                    received = json.loads(sse.readline()[6:])
                    self.assertEqual(received['ts_ns'],e['ts_ns'])
                    with urllib.request.urlopen(url+'/api/status') as reply:
                        self.assertTrue(json.load(reply)['connected'])
                    with urllib.request.urlopen(url+'/api/runs') as reply:
                        self.assertEqual(json.load(reply)[0]['policy'],'fixed')
            with urllib.request.urlopen(url) as reply:
                self.assertIn(b'BigInt',reply.read())
        finally:
            tcp.shutdown(); tcp.server_close()
            http.shutdown(); http.server_close()

if __name__ == '__main__':
    unittest.main()
