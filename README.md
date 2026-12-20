# MdwNfr — Hieroglyphic Writer

MdwNfr is a device-local hieroglyphic writing PWA for iPhone and iPad.
The single production source is this repository's `main` branch and the
published application is https://mdwnfr.sydgouda.workers.dev/.

## Canonical application

The Documents library is the initial view: iPhone list and iPad grid defaults, persistent view/sort choices, a floating lower-right +, uniform white/gold Y3 thumbnails, and contextual Pin/Unpin, Rename, Export and Delete. Pinned names sort alphabetically above other files; unpinned files sort by name or last opened. Names are unique across Documents and Trash. Trash supports individual and multiple restoration and confirmed atomic emptying. Documents and learning preferences are saved
locally in the canonical `mdwnfr-documents` IndexedDB database. No earlier
document database is opened or migrated. Documents can be exported as complete
editable files and imported into the current schema. Deleted files stay in local Trash
until permanently removed; clearing site data still erases both Documents and Trash.

A source-structure test in CI rejects retired UI components, duplicate control IDs,
missing control references and alternate application entrypoints.

The editor stores a sequence of identified quadrats and other objects. Python
authorizes every transaction and determines page, column, silhouette and glyph
geometry. The browser renders the resulting positions and handles touch.
Insert places a cartouche directly. A touch grid sets the table dimensions.
Tables start horizontally and support vertical writing, resizing and movement.
The same keyboard edits the document, Levels, cartouches and cells. Tap a word
to change it, or choose Before or After to insert beside it. Artwork and personal
images retain their placement preview. Format holds style, history and object controls.

Documents → Import accepts native backups, PDF page images and Unicode
hieroglyphs from DOCX body text. Conversion runs on the device. See
[Editor UX](docs/EDITOR_UX.md) for conversion limits and recovery.

Native hieroglyphic signs and predictions are consumed from the separately
maintained `hieroglyphic-keyboard` headless API, pinned by
`keyboard-lock.json`. No second lexicon database or prediction engine is
authored here. `web/worker.js` is the one Python RPC adapter, instantiated in
independent edit and layout workers to keep the writing surface responsive.

## Run and publish

The application version is defined once in `pyproject.toml`.

CI requires Python 3.12, Node 24, pinned Pyodide, and the licensed hieroglyph
font. The build fingerprints **all** packaged assets and refuses incomplete
offline installation manifests. All application editing and prediction happen
on-device, including while offline after a complete install.

Cloudflare Workers publishes the `main` build only via the explicit
`[deploy-cloudflare]` gate or manual deployment dispatch. Publication is
verified against the current hash and complete offline inventory. A git push
or successful CI check alone does not mean a new build is live.

See `docs/EDITOR_UX.md`, `docs/KEYBOARD_INTEGRATION.md`,
`docs/LAYOUT_ENGINE.md`, `docs/RECOVERY_AND_CLIPBOARD.md`, and
`docs/DEPLOYMENT.md` for current contracts and limitations.

Emergency unsaved backups can be imported through the same strict current-schema
validator. Editable source backup files are distinct from text-only sharing.
Local checkpoints and Trash are not external backups and do not survive site-data clearing.

For the local verification commands and browser jobs, see
[Deployment and verification](docs/DEPLOYMENT.md). Both browser engines
test the same packaged assets as the release job. The Adjust button handles
linked text across levels and preserves existing figure sizes.
