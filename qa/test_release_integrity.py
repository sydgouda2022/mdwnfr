import json
from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from check_release import inventory, verify_public


class ReleaseIntegrityTests(unittest.TestCase):
    def test_offline_and_live_digest_checks(self):
        with TemporaryDirectory() as tmp:
            dist = Path(tmp)
            assets = []
            files = {"index.html": b'<meta name="mdwnfr-build" content="1234567890abcdef">',
                     "runtime-status.json": b'{"offline_ready":true,"python_files":["api.py"]}',
                     "worker.js": b"worker", "app.js": b"app", "core/mdwnfr/api.py": b"api",
                     "keyboard-prediction-worker.mjs": b"keyboard",
                     "pdfjs/pdf.min.mjs": b"pdf", "pdfjs/pdf.worker.min.mjs": b"renderer",
                     "vendor/pyodide/pyodide.asm.wasm": b"wasm", "lexicon/lexicon.json": b"{}"}
            for name, data in files.items():
                (dist / name).parent.mkdir(parents=True, exist_ok=True)
                (dist / name).write_bytes(data)
                assets.append({"path": "/" + name, "bytes": len(data), "sha256": sha256(data).hexdigest()})
            (dist / "sw.js").write_bytes(b"sw")
            (dist / "offline-assets.json").write_text(json.dumps({"complete": True, "assets": assets}))
            with self.assertRaisesRegex(ValueError, "Worker does not match"):
                inventory(dist)
            digest = sha256((dist / "offline-assets.json").read_bytes()).hexdigest()
            (dist / "sw.js").write_text(f"const INVENTORY_SHA = '{digest}';")
            hashes = inventory(dist)
            self.assertEqual(hashes["/"], hashes["/index.html"])
            verify_public(hashes, hashes.__getitem__, attempts=1)
            for name in ("/sw.js", "/offline-assets.json", "/app.js", "/"):
                stale = {**hashes, name: "old"}
                with self.assertRaisesRegex(ValueError, "Public release differs"):
                    verify_public(hashes, stale.__getitem__, attempts=1)
            (dist / "app.js").write_bytes(b"bad")
            with self.assertRaisesRegex(ValueError, "Asset mismatch"):
                inventory(dist)
