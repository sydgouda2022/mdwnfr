"""Regression: distinct catalogue identities can share one physical offline asset."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from runtime_inventory import python_inventory, DATA
from offline_publication import SHELL, RUNTIME, publish


class OfflinePublicationTests(unittest.TestCase):
    def test_relative_command_modules_must_ship_with_the_worker(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp)
            (package / "data").mkdir()
            for key in DATA:
                (package / "data" / (key + ".json")).write_text("{}")
            (package / "__init__.py").touch()
            (package / "api.py").write_text("from . import stream, nested as commands")
            (package / "stream.py").touch()
            with self.assertRaisesRegex(ValueError, r"nested\.py"):
                python_inventory(package)
            (package / "nested.py").touch()
            self.assertIn("nested.py", python_inventory(package))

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
                package = dist / 'core/mdwnfr'
                (package / 'data').mkdir(parents=True)
                for key in DATA:
                    (package / 'data' / (key+'.json')).write_text('{}')
                (package / '__init__.py').touch()
                (package / 'api.py').write_text('from .extra import operation')
                (package / 'extra.py').write_text('operation = 1')
                (package / 'test_unshipped.py').touch()
                (dist / 'ui').mkdir()
                (dist / 'ui/extra.mjs').touch()
                (dist / 'ui/panel.css').touch()
                (dist / 'sw.js').touch()
                inventory = python_inventory(package)
                self.assertIn('extra.py', inventory)
                self.assertNotIn('test_unshipped.py', inventory)
                (dist / 'runtime-status.json').write_text(json.dumps({
                    'python_files': inventory, 'offline_ready': ready, 'pyodide_version': 'test'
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
                    (*SHELL, *('core/mdwnfr/'+n for n in inventory),
                     'ui/extra.mjs', 'ui/panel.css', *(RUNTIME if ready else ()), 'artwork/horus-falcon.png')})
                original = (dist / 'offline-assets.json').read_bytes()
                self.assertEqual(publish(dist), result)
                self.assertEqual((dist / 'offline-assets.json').read_bytes(), original)
                self.assertEqual(len(json.loads((dist / 'artwork/catalog.json').read_text())['artworks']), 2)
                (package / 'extra.py').unlink()
                with self.assertRaisesRegex(ValueError, 'Missing editor modules'):
                    publish(dist)


if __name__ == '__main__':
    unittest.main()
