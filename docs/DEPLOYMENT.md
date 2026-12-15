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
