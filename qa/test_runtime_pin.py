import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import vendor_runtime


class RuntimePinTests(unittest.TestCase):
    def test_plausible_module_with_changed_bytes_is_rejected_before_publish(self):
        payload = b"export function loadPyodide() {}\n" + b" " * 16000
        with TemporaryDirectory() as directory:
            root = Path(directory)
            folder = root / "web/vendor/pyodide"
            folder.mkdir(parents=True)
            target = folder / "pyodide.mjs"
            target.write_bytes(b"previous")
            with patch.object(vendor_runtime, "urlopen", return_value=io.BytesIO(payload)):
                with self.assertRaisesRegex(ValueError, "checksum differs"):
                    vendor_runtime.vendor(root)
            self.assertEqual(target.read_bytes(), b"previous")
            self.assertEqual(list(folder.iterdir()), [target])
