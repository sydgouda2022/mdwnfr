"""Build the single static Cloudflare Workers asset bundle from source."""
from pathlib import Path
from shutil import copy2
import hashlib, json
from runtime_assets import inspect
from runtime_inventory import python_inventory
from shutil import copytree, rmtree, ignore_patterns
ROOT=Path(__file__).resolve().parents[1]
DEST=ROOT/'dist'
if DEST.exists():rmtree(DEST)
copytree(ROOT/'web',DEST,ignore=ignore_patterns('__pycache__','*.pyc','.DS_Store'))
from pdf_assets import install_pdfjs
install_pdfjs(ROOT, DEST)
package = ROOT / 'core/mdwnfr'
python_files = python_inventory(package)
for name in python_files:
    target = DEST / 'core/mdwnfr' / name
    target.parent.mkdir(parents=True, exist_ok=True)
    copy2(package / name, target)
# The runtime is self-hosted. A release without the licensed font is invalid.
font=ROOT/'web/assets/fonts/hieroglyphs.woff2'
if not font.is_file() or font.stat().st_size<1000 or font.read_bytes()[:4]!=b'wOF2':
    raise ValueError('Missing verified local hieroglyphic font')

artwork_catalog = json.loads((ROOT/'core/mdwnfr/data/artwork_catalog.json').read_text(encoding='utf-8'))
if artwork_catalog['count'] != len(artwork_catalog['artworks']):
    raise ValueError('Clip-art catalog count mismatch')
seen_artwork=set()
for artwork in artwork_catalog['artworks']:
    if artwork['id'] in seen_artwork:
        raise ValueError('Duplicate clip-art identifier')
    seen_artwork.add(artwork['id'])
    path=ROOT/'web'/'artwork'/artwork['file']
    if path.parent != ROOT/'web'/'artwork' or not path.is_file():
        raise ValueError('Clip-art asset missing or invalid path: '+artwork['id'])
    if hashlib.sha256(path.read_bytes()).hexdigest() != artwork['sha256']:
        raise ValueError('Clip-art asset fingerprint mismatch: '+artwork['id'])
# Contour geometry is packaged as verified Python data, never inferred by
# the visual page. Fail the build if the contour table lags the source assets.
profile_path=ROOT/'core/mdwnfr/data/artwork_silhouettes.json'
profiles=json.loads(profile_path.read_text(encoding='utf-8'))
if (profiles.get('format')!='mdwnfr-silhouette-v2' or profiles.get('rows')!=256
        or profiles.get('columns')!=256 or set(profiles.get('entries',{}))!=seen_artwork):
    raise ValueError('Missing or invalid 2D silhouette inventory')
for artwork in artwork_catalog['artworks']:
    entry=profiles['entries'][artwork['id']]
    if entry.get('sha256')!=artwork['sha256'] or not isinstance(entry.get('mask'),str):
        raise ValueError('Outdated 2D silhouette: '+artwork['id'])
    import base64
    try:
        bits=base64.b64decode(entry['mask'],validate=True)
    except ValueError as exc:
        raise ValueError('Invalid silhouette encoding: '+artwork['id']) from exc
    if len(bits)!=8192 or not any(bits):
        raise ValueError('Invalid silhouette bitmap: '+artwork['id'])
copy2(ROOT/'core/mdwnfr/data/artwork_catalog.json', DEST/'artwork/catalog.json')
# The pinned headless keyboard owns the sole browser prediction corpus.
# Validate the published JSON structure and lock checksum before packaging.
catalog=DEST/'lexicon/lexicon.json'
raw=catalog.read_bytes()
from catalog_integrity import validate_release_catalog
validate_release_catalog(raw)
lock=json.loads((ROOT/'keyboard-lock.json').read_text(encoding='utf-8'))
keyboard_sha=lock['dependencies']['hieroglyphic-keyboard']['lexicon_sha256']
if not isinstance(keyboard_sha,str) or len(keyboard_sha)!=64 or any(c not in '0123456789abcdef' for c in keyboard_sha):
    raise ValueError('Invalid pinned keyboard checksum')
if keyboard_sha != hashlib.sha256((DEST/'lexicon/lexicon.json').read_bytes()).hexdigest():
    raise ValueError('Keyboard lock does not match published browser dictionary')
(DEST/'keyboard-release-pin.json').write_text(json.dumps({'sha256':keyboard_sha},sort_keys=True)+'\n',encoding='utf-8')
print('Built:',DEST)
runtime=inspect()
runtime['python_files']=python_files
(DEST/'runtime-status.json').write_text(json.dumps(runtime,sort_keys=True,separators=(',',':')),encoding='utf-8')
print('Offline runtime:', 'READY' if runtime['offline_ready'] else 'NOT READY (development/CDN only)')

# Runtime status, pinned keyboard metadata and the verified artwork catalog
# are part of the release. Hash only after generating these deterministic
# files, but before writing release-specific HTML and service-worker data,
# which would otherwise create a circular fingerprint.
digest=hashlib.sha256()
for asset in sorted(p for p in DEST.rglob('*') if p.is_file()):
    digest.update(asset.relative_to(DEST).as_posix().encode('utf-8'))
    digest.update(b'\0')
    digest.update(hashlib.sha256(asset.read_bytes()).digest())
release=digest.hexdigest()[:16]
index=DEST/'index.html'
index.write_text(index.read_text(encoding='utf-8').replace(
    'name="mdwnfr-build" content="development"',
    f'name="mdwnfr-build" content="{release}"'),encoding='utf-8')


# Publish an integrity-checked atomic offline precache inventory.
from offline_publication import publish
publication=publish(DEST)
print('Offline publication:', 'COMPLETE' if publication['complete'] else 'SHELL ONLY',
      f'({len(publication["assets"])} checked assets)')

# Content-addressed service-worker cache for repeatable IDE rebuilds.
import re
cache_fingerprint=hashlib.sha256((DEST/'offline-assets.json').read_bytes()+(DEST/'sw.js').read_bytes()).hexdigest()[:16]
sw=DEST/'sw.js'
sw_source=sw.read_text(encoding='utf-8')
sw_source=re.sub(r"const CACHE = 'mdwnfr-offline-[^']+';",
                 f"const CACHE = 'mdwnfr-offline-{cache_fingerprint}';",sw_source)
inventory_sha=hashlib.sha256((DEST/'offline-assets.json').read_bytes()).hexdigest()
sw_source=sw_source.replace("const INVENTORY_SHA = 'development';",
                            f"const INVENTORY_SHA = '{inventory_sha}';")
sw.write_text(sw_source,encoding='utf-8')
