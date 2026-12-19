# Stabilization record

Baseline for the first completion wave, 15 December 2026.
The source was main at 495ac125c45933f3a7f7450e80d6be201f247b75.
The reviewed public v0.4.0 fingerprint was ffd768b6a53519fb, with 130
listed assets. Record the next accepted artifact separately before release.
A source archive alone cannot recreate the byte-identical live font.

## Reproduction and evidence

- Run the commands in [Deployment](DEPLOYMENT.md) with Python 3.12, Node 24
  and Playwright 1.56.1. Check the keyboard lock before building.
- The former level-placement cutoff failed six of eight combinations of
  100, 500, 1000 and 1500 mm preceding levels and two directions. See
  test_register_composition.py for the added negative displacement check
  and atomic rejection inside a fixed-width parent. The user's original
  failing document was unavailable.
- test_persistent_tabs.mjs uses a disposable persistent profile per engine.
  A stale tab attempts a higher revision with an old base. Verify the newer
  name, revision, document and library index after a complete browser restart.
  test_release_update.mjs separately stops its own origin to test offline use.
- test_portable_artwork.py exercises a nested caption, Adjust, history and
  import with embedded artwork. test_document_import.py covers supported
  fixed-paper records and malformed imports. test_document_backup.mjs checks
  native backup and Trash in browser storage. Do not use personal documents
  as committed fixtures.
- [Figure composition](FIGURE_COMPOSITION.md) covers provisional measurements,
  fixed artwork, local grids and one-step caption and figure adjustment.
  Keep the historical review separate from geometry tests.
- test_unsaved_recovery.mjs injects a QuotaExceededError in a disposable tab
  after the document write is queued. Check that both stores roll back and
  that the emergency download opens under a fresh ID with embedded artwork.
  This simulates a failed write. Actual OS storage pressure remains a device test.
- Open work includes physical iPad and iPhone Safari, signed-off historical profiles, complete
  reference scenes and physical print review. The release rollback test exercises
  cache retention with a damaged upgrade and a simulated return to the prior build. Browser emulation
  alone cannot certify these.

## Earlier proposals

| PR | Disposition for this wave |
|---|---|
| #57 | Ported the extent-based placement idea. The new implementation uses the actual aligned displacement and tests both sides of the old cutoff. Compare before closing the draft. |
| #35 | Adopted the persistent two-tab scenario independently. Keep the separate offline restart test. Evaluate remaining cache diagnostics only against a reproduced device failure. |
| #32 | Automatic composition handles a centered D36 and V28 pair. Legacy overlay fields remain discarded. |
| #16 | Review remaining visual differences individually using ink-bounded divider, nested entry and cartouche geometry tests. Keep the later closed-interior protection rule. |

## Desktop audit crosswalk

Use the [dated register](DESKTOP_QA_2026-12-06.md) for original observations.
A test reference identifies the regression surface and does not certify a
visual issue on every device. This table supersedes earlier feature choices.

| Findings | Current disposition and next verification |
|---|---|
| F01 | Native backups, PDF page images and DOCX body words are covered by library tests. |
| F02–F03 | Verify grouped horizontal cartouches in cartouche geometry and the two Horus identities in artwork review. |
| F04–F06 | Desktop QA covers formulas. Nested entry checks direct writing and the contextual Edit path. |
| F07 | Retain wider desktop panels. Inspect tablet split view during interface review. |
| F08–F12 | Register and linked browser tests cover wrapping and link workflows. Continue fixed-width and touch review. |
| F13–F15 | Verify status clearing, asset names and local image labels after switching documents and restoring backups. |
| F16–F20 | Keep zoom and panel improvements. Track drag stability, occlusion and repeated reopening in tablet review. |
| F21 | Undo and Redo belong in Format. Desktop QA rejects extra header buttons. |
| F22–F24 | Retain explicit spelling commit and pending Backspace. Test direct mode persistence in keyboard end-to-end. |
| F25–F28 | Search, printed readings and visible dictionary IDs were withdrawn. Preserve glyph-only choices and source provenance in data. Review installed sign identities separately. |
| F29 | Swipe the spelling strip or use arrows, Home, End and Page keys. Keyboard navigation QA exercises long lists and rotation. |
| F30–F33 | Test My Words save, edit, duplicates and labels in desktop QA and touch review. |
| F34–F37 | Shared artwork, nested scope paths and keyboard groups belong to register and touch acceptance. |
| F38–F40 | Keep color validation and empty-selection feedback. Check native picker behavior on physical devices. |
| F41–F42 | Keep provisional style status and derived direction. Review period rules before adding selectors. |
| F43–F44 | Confirm distinct insertion icons and input-neutral empty-state text in visual review. |
| F45 | Linked browser acceptance checks changed and no-op feedback. 49 drawings have provisional measurements. Group scale and placement pass the scene tests. Review the remaining artwork and reference scenes. |
| F46–F48 | Verify personal deletion, empty artwork results and loading feedback in desktop and tablet review. |

## Retired editor paths

- Permanent deletion uses the confirmed Trash inventory. The old direct
  remove function had only test callers. Restoration now always receives
  the selected entries, including their deletion timestamps and generations.
  The recovery tests exercise stale confirmations and checkpoint cleanup.
- The spelling strip and persistent suggestions toggle replaced the second
  composer and expanded predictions grid. Removed their unused CSS along
  with unreachable margin fields, position controls and the empty lexicon
  notice. The active offline notice still reports installation problems.
- The browser lets IndexedDB clone snapshot records on write. Snapshot byte
  counts are computed once per checkpoint. Existing backup decoding and
  recovery metadata formats are unchanged.
