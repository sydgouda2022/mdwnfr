"""Ship just the PDF.js renderer, worker and license. No CDN at runtime."""
import hashlib
import subprocess
import tarfile
import tempfile
from pathlib import Path

VERSION = "5.4.624"
FILES = {
    "legacy/build/pdf.min.mjs": "246b088f414359637e6403753a1e815caa4bd20e9c645be4b5ef4c89f405aafa",
    "legacy/build/pdf.worker.min.mjs": "88b29a656ecf0b104c2ef1b620be099c523be2a57f27fbb8a42bdac6b8c9a4c0",
    "LICENSE": "0d542e0c8804e39aa7f37eb00da5a762149dc682d7829451287e11b938e94594",
}


def install_pdfjs(root, dist):
    dest = dist / "pdfjs"
    dest.mkdir()
    for folder in (root, root.parent):
        package = folder / "node_modules/pdfjs-dist"
        if all((package / p).is_file() for p in FILES):
            data = {p: (package / p).read_bytes() for p in FILES}
            if all(hashlib.sha256(data[p]).hexdigest() == digest for p,digest in FILES.items()):
                break
    else:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["npm", "pack", "--ignore-scripts", "--silent",
                            "pdfjs-dist@" + VERSION], cwd=tmp, check=True, timeout=180)
            with tarfile.open(Path(tmp) / f"pdfjs-dist-{VERSION}.tgz") as tgz:
                data = {p: tgz.extractfile("package/" + p).read() for p in FILES}
    for path, digest in FILES.items():
        if hashlib.sha256(data[path]).hexdigest() != digest:
            raise ValueError("Unexpected PDF.js asset " + path)
        (dest / Path(path).name).write_bytes(data[path])
