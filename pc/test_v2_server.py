import copy
import io
import json
from pathlib import Path
import tempfile
import socket
import threading
import urllib.request
from server import Handler, ThreadingHTTPServer, IngestServer, IngestHandler
import unittest
from server import Hub
from round2_ui import canonical_runs

FIXTURE = Path(__file__).resolve().parent.parent / 'round2/tests/fixtures/v2-display.jsonl'

class V2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.hub = Hub(self.tmp.name)
        self.events = [json.loads(s) for s in FIXTURE.read_text().splitlines()]
    def tearDown(self):
        self.tmp.cleanup()
    def test_exact_v2_fixture_and_loss(self):
        for e in self.events:
            self.hub.ingest(e)
        self.assertEqual(self.hub.errors, 0)
        self.assertEqual(len(self.hub.events), 10)
        self.assertEqual(self.hub.phases['SYNTHETIC_UI_PROTOCOL'][-1]['phase_name'], 'sparse')
        old = next(e for e in self.events if e['kind']=='scheduler_choice')
        retained = dict(old, seq=1, selection_id='3', fresh_slice=0, slice_decision_id='5', origin=4, slice_origin=2)
        self.hub.ingest(retained)
        gaps = [e for e in self.hub.events if e['kind']=='gap']
        self.assertEqual(gaps[-1]['reason'],'scheduler_selection_sequence')
        last = self.hub.latest_choices[('SYNTHETIC_UI_PROTOCOL',1)]
        self.assertEqual(last['slice_decision_id'],'5')
        self.assertEqual(last['slice_origin'],2)
        self.assertEqual(last['origin'],4)
    def test_no_ack_implies_use_or_made_up_metadata(self):
        proposal = next(e for e in self.events if e['kind']=='model_decision')
        self.hub.ingest(proposal)
        self.assertFalse(self.hub.latest_choices)
        self.assertFalse(self.hub.starts)
        self.assertTrue(self.hub.events[-1]['kernel_accepted'])
    def test_decimal_choice_validation_and_legacy(self):
        choice = next(e for e in self.events if e['kind']=='scheduler_choice')
        for change in [{'selection_id':2**60},{'effective_slice_ns':None},{'v':1}]:
            e=dict(choice,**change)
            with self.assertRaises(ValueError):self.hub.ingest(e)
        # v1 legacy fields stay valid and never acquire fake choice context.
        e={'v':1,'run_id':'old','source':'collector','seq':0,'ts_ns':'9007199254740993','kind':'run_start','policy':'eevdf'}
        self.hub.ingest(e)
        self.assertEqual(self.hub.starts['old']['ts_ns'],'9007199254740993')
    def test_snapshot_retains_phase_and_clean_end_after_trim(self):
        from collections import deque
        self.hub.events=deque(maxlen=3)
        for e in self.events:self.hub.ingest(e)
        ending={'v':2,'run_id':'SYNTHETIC_UI_PROTOCOL','fixture':True,'source':'collector','cpu':0,'seq':2,'kind':'run_end','ts_ns':'5000000000'}
        self.hub.ingest(ending)
        for j in range(4):self.hub.ingest(dict(ending,kind='heartbeat',seq=3+j,ts_ns=str(5000000001+j)))
        http=ThreadingHTTPServer(('127.0.0.1',0),Handler);http.hub=self.hub;http.daemon_threads=True
        threading.Thread(target=http.serve_forever,daemon=True).start()
        try:
            with urllib.request.urlopen('http://127.0.0.1:'+str(http.server_port)+'/events',timeout=3) as sse:
                self.assertEqual(sse.readline(),b'event: snapshot\n')
                snapshot=json.loads(sse.readline()[6:])
                self.assertTrue(any(e['kind']=='run_start' for e in snapshot))
                self.assertTrue(any(e['kind']=='phase' and e['phase_name']=='sparse' for e in snapshot))
                self.assertTrue(any(e['kind']=='run_end' for e in snapshot))
        finally:http.shutdown();http.server_close()

    def test_real_v2_tcp_sse_and_routes(self):
        tcp=IngestServer(('127.0.0.1',0),IngestHandler);tcp.hub=self.hub
        http=ThreadingHTTPServer(('127.0.0.1',0),Handler);http.hub=self.hub;http.daemon_threads=True
        http.round2_runs=Path(self.tmp.name)/'canonical'
        for server in (tcp,http):threading.Thread(target=server.serve_forever,daemon=True).start()
        url='http://127.0.0.1:'+str(http.server_port)
        try:
            with socket.create_connection(tcp.server_address) as sender:
                with urllib.request.urlopen(url+'/events',timeout=3) as sse:
                    self.assertEqual(sse.readline(),b'event: snapshot\n');sse.readline();sse.readline()
                    sender.sendall(('\n'.join(json.dumps(e) for e in self.events)+'\n').encode())
                    received=[]
                    while len(received)<len(self.events):
                        line=sse.readline()
                        if line.startswith(b'data: '):received.append(json.loads(line[6:]))
                    self.assertEqual([e['kind'] for e in received],[e['kind'] for e in self.events])
                    self.assertEqual(received[3]['slice_decision_id'],'7')
                    self.assertTrue(all(e['fixture'] for e in received))
            with urllib.request.urlopen(url) as reply:self.assertIn(b'Round 2',reply.read())
            with urllib.request.urlopen(url+'/v1') as reply:self.assertNotIn(b'id="round2"',reply.read())
            with urllib.request.urlopen(url+'/api/round2/runs') as reply:self.assertEqual(json.load(reply),[])
            with urllib.request.urlopen(url+'/api/runs') as reply:self.assertEqual(json.load(reply),[])
        finally:
            tcp.shutdown();tcp.server_close();http.shutdown();http.server_close()

    def test_compact_canonical_summary_only(self):
        root=Path(self.tmp.name)/'canonical';run=root/'trial';run.mkdir(parents=True)
        (run/'summary.json').write_text(json.dumps({'run_id':'trial','status':'completed','phases':[]}))
        (run/'settings.json').write_text(json.dumps({'model':'dt','mixture':'memory'}))
        # Deliberately invalid raw history proves the compact route does not load it.
        (run/'events.jsonl').write_text('NOT JSON / DO NOT READ\n')
        x=canonical_runs(root)
        self.assertEqual(x[0]['settings']['model'],'dt')
        self.assertEqual(x[0]['summary']['status'],'completed')
        calibration=x[0]['summary'];calibration.update(not_acceptance=True,not_training=False,integrity={'valid':True})
        (run/'settings.json').write_text(json.dumps({'split':'fit','policy':'eevdf'}))
        (run/'summary.json').write_text(json.dumps(calibration))
        eligible=canonical_runs(root)[0]
        self.assertTrue(eligible['valid_measurement'])
        self.assertTrue(eligible['eligible_for_comparison'])
        self.assertTrue(eligible['eligible_for_calibration'])
        self.assertFalse(eligible['eligible_for_acceptance'])
        value=x[0]['summary'];value.update(aborted_campaign=True,aborted_campaign_reason='perf loss',not_training=True,not_acceptance=True,integrity={'valid':True})
        (run/'summary.json').write_text(json.dumps(value))
        excluded=canonical_runs(root)[0]
        self.assertFalse(excluded['eligible_for_comparison'])
        self.assertEqual(excluded['exclusion_reason'],'perf loss')

    def test_saved_review_stream_and_path_boundary(self):
        import urllib.error
        root=Path(self.tmp.name)/'canonical';run=root/'saved';run.mkdir(parents=True)
        raw=FIXTURE.read_bytes();(run/'events.jsonl').write_bytes(raw)
        http=ThreadingHTTPServer(('127.0.0.1',0),Handler);http.hub=self.hub;http.round2_runs=root
        threading.Thread(target=http.serve_forever,daemon=True).start()
        url='http://127.0.0.1:'+str(http.server_port)+'/api/round2/events?run_id='
        try:
            with urllib.request.urlopen(url+'saved') as response:
                self.assertEqual(response.headers['Content-Type'],'application/x-ndjson')
                self.assertEqual(response.read(),raw)
            for run_id,code in [('..',400),('missing',404),('%2Fetc',400)]:
                with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(url+run_id)
                self.assertEqual(error.exception.code,code)
            (root/'linked').symlink_to(run,target_is_directory=True)
            with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(url+'linked')
            self.assertEqual(error.exception.code,404)
        finally:http.shutdown();http.server_close()

if __name__=='__main__':unittest.main()
