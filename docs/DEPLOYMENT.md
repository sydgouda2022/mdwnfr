# Deployment — one production route

- GitHub source authority: `sydgouda2022/mdwnfr` branch `main`.
- Cloudflare application: https://mdwnfr.sydgouda.workers.dev/.
- Cloudflare Worker: `worker.mjs`, serving `dist/` assets directly.
- No alternate build publishers, alternate editor UI bundles or compatibility
  editions are maintained.

The core workflow validates the pinned keyboard API, Unicode glyph/font
assets, Python document transactions and layout, and the offline publication
manifest. The browser workflow verifies touch editing using Chromium/WebKit.
`tools/build_static.py` computes a fingerprint from every packaged file.
A production release requires explicit `[deploy-cloudflare]` or manual
dispatch and is accepted only after the public build hash and offline asset
inventory match the local package.

The PWA keeps the prior verified cache during atomic activation. Locally
stored documents are not synchronized to a server or backed up externally.

## Verification and promotion

The CI workflow builds once per run and uploads a tar archive of the complete
dist directory. Its artifact ID and SHA-256 are passed to both browser jobs
and the publish job. The browser workflow is called by CI. Run CI manually
with deployment disabled to test a branch. A browser job runs each matching
script in its own process with a six-minute timeout. A failed script is
reported even when later checks pass. The two engines run independently.

The publish job requires successful core and browser jobs, a main branch
push bearing the deployment marker or an explicit deploy dispatch on main,
and a final check against the current main SHA. The retired CUTOVER_ENABLED
variable has no effect. Cloudflare credentials are available only in the
publish step. The public check compares the index, start URL, service worker,
offline inventory and all listed assets to the accepted bundle.

## Local checks

Use Python 3.12, Node 24, the pinned keyboard and the font and runtime setup
in the CI workflow. Run these commands at the repository root.

```sh
python tools/verify.py source
python tools/vendor_runtime.py
python tools/verify.py bundle
npm install --no-save --package-lock=false playwright@1.56.1
npx playwright install --with-deps chromium webkit
python -m http.server 8123 --bind 127.0.0.1 --directory dist
```

With that server running, execute the following in a second terminal.

```sh
python tools/verify.py chromium
python tools/verify.py webkit
```

After preparing the runtime, running `python tools/verify.py` without a
group runs both source and bundle checks. Both browser jobs also exercise
nested table and cartouche entry. The font bounds and legacy Chromium-only
keyboard checks run in the Chromium job. The keyboard end-to-end suite runs
in both. Physical iPad and iPhone checks remain a separate release review.

Before a production change retain the previous accepted archive and record
the worker version and supported schema. In a failed rollout, pause further
deployment, preserve local edits and check saved-file compatibility before
selecting an earlier Worker version. Use a forward fix for incompatible
records. Repeat the public check with the matching extracted archive and
smoke-test reopen and offline startup. Never reset the local document store
to diagnose an upgrade.

## Offline update checks

The build pins each Pyodide 0.27.8 file to the checked-in SHA-256 list in
`tools/pyodide-0.27.8.sha256`. Review new runtime bytes before changing a pin.
The service worker carries the hash of its own inventory. The editor checks
the cache named by the controlling worker on the runtime response. A complete
older cache cannot hide an incomplete active one.

Normal updates wait for all open app windows to close. Finish edits and close
every tab or installed window, then reopen after activation. A rapid reopen
may continue on the previous release. A lone window can request immediate
recovery if it detects mismatched HTML before it starts editing. Failed
downloads preserve the previous cache. A repair of an existing installation
keeps surviving entries and only accepts replacements matching its hashes.

For an isolated rehearsal, supply two trusted, complete builds with different
fingerprints and the same document schema. Run the following from the newer
checkout after installing both Playwright engines.

```sh
node tools/rehearse_update.mjs ../previous/dist dist
```

The tool serves one loopback origin and uses disposable browser profiles.
Check the three fingerprints and the word counts 1, 2 and 3 in each engine.
This covers the local update and downgrade path. A Cloudflare rollback still
requires the actual accepted archive and production approval.

## Timing comparisons

Serve each build on a separate loopback port, then run
`node tools/benchmark_editor.mjs 8132 8133`. Chromium alternates five empty
profiles per build. Each profile runs six cycles of a one-word paste, a
500-word paste into the same document and a measured figure adjustment
in a new document. Group output by build and trial. Count cold starts once
per trial and use the last heap sample per trial. Report median and nearest
rank p95 for warm operations. Investigate repeatable changes above 10%.

Cold start ends when Create is enabled. Paint time uses two animation frames
after word count and rendered words change. Save time measures a documents
transaction through IndexedDB completion and excludes the autosave delay.
Worker bytes are JSON-encoded outbound messages during each measured paste.
Adjust time ends at the success message. The 100 ms heap sampler measures
the Chromium window JavaScript heap. Native allocations, worker heaps, total
device memory and physical touch latency need separate profiling. These
instrumented runs disable service workers to isolate editor costs.


## PDF rendering dependency

The build uses npm to obtain pdfjs-dist 5.4.624 when a verified local package
is unavailable. The build copies only the legacy module, worker and license.
All three SHA-256 values are pinned in tools/pdf_assets.py. The offline
inventory and release check require both executable files. Runtime imports
resolve on the application origin. No document is sent to the npm registry.
