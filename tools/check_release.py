"""Compare the offline inventory with the unpacked artifact and optionally Cloudflare."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import argparse
import json
import re
import subprocess
import time

ORIGIN = "https://mdwnfr.sydgouda.workers.dev"


def inventory(dist):
    manifest = (dist / "offline-assets.json").read_bytes()
    publication = json.loads(manifest)
    runtime = json.loads((dist / "runtime-status.json").read_bytes())
    if publication.get("complete") is not True or runtime.get("offline_ready") is not True:
        raise ValueError("Incomplete runtime or offline package")
    hashes = {}
    for item in publication["assets"]:
        path = item["path"]
        if (not path.startswith("/") or path.startswith("//") or ".." in Path(path).parts
                or path in hashes):
            raise ValueError(f"Invalid or duplicate asset {path}")
        data = (dist / path[1:]).read_bytes()
        if len(data) != item["bytes"] or sha256(data).hexdigest() != item["sha256"]:
            raise ValueError(f"Asset mismatch {path}")
        hashes[path] = item["sha256"]
    required = {"/index.html", "/worker.js", "/app.js", "/keyboard-prediction-worker.mjs",
                "/vendor/pyodide/pyodide.asm.wasm", "/lexicon/lexicon.json", "/runtime-status.json",
                "/core/mdwnfr/api.py", "/pdfjs/pdf.min.mjs", "/pdfjs/pdf.worker.min.mjs"}
    required.update("/core/mdwnfr/" + name for name in runtime["python_files"])
    if missing := required - hashes.keys():
        raise ValueError(f"Missing offline assets {sorted(missing)}")
    if not re.search(rb'name="mdwnfr-build" content="[a-f0-9]{16}"', (dist / "index.html").read_bytes()):
        raise ValueError("Missing release fingerprint")
    hashes["/offline-assets.json"] = sha256(manifest).hexdigest()
    worker = (dist / "sw.js").read_bytes()
    if f"const INVENTORY_SHA = '{hashes['/offline-assets.json']}';".encode() not in worker:
        raise ValueError("Worker does not match offline inventory")
    hashes["/sw.js"] = sha256(worker).hexdigest()
    hashes["/"] = hashes["/index.html"]
    return hashes


def public_digest(path):
    data = subprocess.check_output([
        "curl", "--fail", "--silent", "--show-error", "--location", "--max-time", "25",
        "--header", "Cache-Control: no-cache", ORIGIN + path])
    return sha256(data).hexdigest()


def verify_public(expected, fetch=public_digest, attempts=6):
    def matches(path):
        try:
            return fetch(path) == expected[path]
        except subprocess.CalledProcessError:
            return False

    pending = list(expected)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for attempt in range(attempts):
            if attempt:
                time.sleep(5)
            pending = [path for path, match in zip(pending, pool.map(matches, pending)) if not match]
            if not pending:
                return
    raise ValueError(f"Public release differs at {pending}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    hashes = inventory(Path("dist"))
    if args.live:
        verify_public(hashes)
    print("Verified", len(hashes), "public paths" if args.live else "packaged paths")
