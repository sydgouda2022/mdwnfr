# Document recovery and clipboard contract

MdwNfr stores documents locally in IndexedDB, not in a remote account. The Documents library now exposes Import, Export and recoverable Trash for the current document schema; it does not expose the internal History checkpoints. Internal recovery checkpoints are not independent backups and cannot survive browser data clearing or device loss.

## Revision safety

Document saves, renames, deletes, and internal restore transactions compare exact persisted revisions inside IndexedDB readwrite transactions. Stale tabs cannot overwrite newer committed content. Spelling preferences and My Words instead use atomic intent-based profile updates so a second tab cannot erase a first tab's new choices. Preference maps retain the highest-weighted 2048 spellings; My Words supports up to 5000 entries.

Uncommitted editor changes trigger a before-unload warning, and a failed autosave exposes an emergency **Export unsaved** button. Use it before closing or reloading and keep the downloaded copy safely; the Documents library can import that copy through the same strict Python validation used for ordinary backups. Import assigns a fresh document ID and asks for a unique name when needed. The last saved copy stays in the library.

## Internal recovery checkpoints for large documents

Normal automatic history has a 40 MiB budget and 48-point aging policy. Documents larger than the budget, up to a 120 MiB upper bound, receive **best-effort** automatic oversized checkpoints in a separate transaction. A backup-quota failure cannot cancel an otherwise valid document save. Only the latest oversized auto checkpoint is retained. The internal restore primitive attempts a reversible pre-restore checkpoint, regardless of the automatic budget. There is no document History interface; Trash is distinct from the internal snapshots.

No browser storage technique can promise recovery after full quota exhaustion, cleared site data, device loss, or crash before a checkpoint completes. Export a complete editable document file before clearing site data, transferring devices or uninstalling. Trash remains local and is not a backup.

## Clipboard provenance

MdwNfr uses Unicode plain text for external programs and its private rich-fragment format when the browser supports clipboard custom data. Native clipboard events use `application/x-mdwnfr-fragment+json`; the asynchronous Clipboard API uses the browser's `web ` custom-format prefix. Unknown clipboard content is treated as plain Unicode, and matching text alone never triggers a hidden rich-object paste. Browser permission denial can fall back to the current tab's internal clipboard; the app reports when content is only available inside MdwNfr.

Rich clipboard objects and any documents processed through the Python validation core are validated before use. Object IDs are regenerated on paste.

## Fresh canonical document database

The current editor uses only the `mdwnfr-documents` IndexedDB database.
It does not open or migrate records from the former application
namespace. User-selected current-schema backups can be imported. Earlier device-local documents are intentionally not displayed in
the new Documents library. This clean namespace is separate from the pinned
keyboard's verified dictionary cache.

## Import and calculation limits

- Editable backups accept the current schema in the raw or exported envelope.
  The browser checks 120 MiB and 64 JSON containers before sending data to a
  worker. The document model allows at most 12 nested levels. Rejected imports
  leave existing documents and recovery checkpoints intact.
- Local PNG, JPEG and WebP files must match their declared type, fit 8 MiB,
  and declare sides up to 16,000 pixels with at most 50 million pixels total.
  The browser checks dimensions before decoding, then normalizes to a PNG
  with a longest side of 1,600 pixels or less. The SVG path is reserved for
  verified bundled artwork. Embedded PNGs in backups have a separate limit of
  8 MiB, 4,096 pixels per side and 5 million pixels total.
- A table can have 24 rows and 12 columns. Each formula allows 160 characters,
  up to 4,096 expanded range cells, 32 active cell evaluations and 256 bits
  per numerator or denominator. Arithmetic and aggregate results have a
  magnitude limit of 9,999,999. A failed calculation reports a cell error
  while other cells remain editable.
