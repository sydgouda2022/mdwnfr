"""Regression: distinct catalogue identities can share one physical offline asset."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from offline_publication import SHELL, RUNTIME, publish


class OfflinePublicationTests(unittest.TestCase):
    def test_shared_artwork_path_is_published_once_in_each_release_mode(self):
        for ready in (True, False):
            with self.subTest(offline_ready=ready), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                dist = root / 'dist'
                (root / 'pyproject.toml').write_text('[project]\nversion="0.0.1"\n', encoding='utf-8')
                for name in (*SHELL, *RUNTIME, 'artwork/horus-falcon.png'):
                    path = dist / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(name.encode('utf-8'))
                (dist / 'runtime-status.json').write_text(json.dumps({
                    'offline_ready': ready, 'pyodide_version': 'test'
                }), encoding='utf-8')
                (dist / 'artwork/catalog.json').write_text(json.dumps({'artworks': [
                    {'id': 'horus-falcon', 'file': 'horus-falcon.png'},
                    {'id': 'horus-falcon-raster', 'file': 'horus-falcon.png'}
                ]}), encoding='utf-8')
                result = publish(dist)
                paths = [entry['path'] for entry in result['assets']]
                self.assertEqual(paths.count('/artwork/horus-falcon.png'), 1)
                self.assertEqual(len(paths), len(set(paths)))
                self.assertEqual(set(paths), {'/' + name for name in
                    (*SHELL, *(RUNTIME if ready else ()), 'artwork/horus-falcon.png')})
                original = (dist / 'offline-assets.json').read_bytes()
                self.assertEqual(publish(dist), result)
                self.assertEqual((dist / 'offline-assets.json').read_bytes(), original)
                self.assertEqual(len(json.loads((dist / 'artwork/catalog.json').read_text())['artworks']), 2)


if __name__ == '__main__':
    unittest.main()
