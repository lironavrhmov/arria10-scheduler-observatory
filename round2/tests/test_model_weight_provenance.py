#!/usr/bin/env python3
"""Build snapshots must include trained headers, including concurrent edits."""
import json,pathlib,sys,tempfile,unittest
ROOT=pathlib.Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT/'round2/scripts'))
import artifact_manifest as artifact
class Weights(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(prefix='SYNTHETIC_WEIGHTS_',dir=ROOT/'round2/tests');self.addCleanup(self.tmp.cleanup);self.root=pathlib.Path(self.tmp.name)
  for group,spec in artifact.GROUPS.items():
   for name in spec['sources']+spec['outputs']:
    p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text('SYNTHETIC '+name)
  self.weight=self.root/'round2/models/dt.h';self.weight.write_text('SYNTHETIC weightsA')
 def test_concurrent_weight_edit_rejected(self):
  artifact.build('control','begin',self.root);self.weight.write_text('SYNTHETIC weightsB')
  with self.assertRaisesRegex(RuntimeError,'source changed while compiling'):artifact.build('control','finish',self.root)
 def test_snapshot_cache_detects_weight_corruption(self):
  for g in artifact.GROUPS:artifact.build(g,'begin',self.root);artifact.build(g,'finish',self.root)
  p,_=artifact.freeze(self.root);m=p['build_manifests'][1]
  self.assertIn('round2/models/dt.h',[r['path']for r in m['sources']])
  captured=self.root/'round2/artifacts/build-sources'/m['source_snapshot_sha256']/'round2/models/dt.h';self.assertEqual(captured.read_text(),'SYNTHETIC weightsA')
  self.weight.write_text('SYNTHETIC weightsB');again,_=artifact.freeze(self.root);self.assertEqual(again['source_snapshot_sha256'],p['source_snapshot_sha256'])
  captured.chmod(0o644);captured.write_text('SYNTHETIC corrupt')
  with self.assertRaisesRegex(RuntimeError,'corrupt build-time source'):artifact.freeze(self.root)
 def test_new_header_during_compile_rejected(self):
  artifact.build('control','begin',self.root);(self.root/'round2/models/gbt.h').write_text('SYNTHETIC new weights')
  with self.assertRaisesRegex(RuntimeError,'source changed while compiling'):artifact.build('control','finish',self.root)
if __name__=='__main__':unittest.main()
