# Desktop QA resolution — 6 December 2026

> Historical record. See [the stabilization crosswalk](STABILIZATION.md) for later product decisions and remaining work.

This change addresses the 48 findings from the ordinary-user desktop audit. It includes the relevant launcher and nested-writing work from PR #45, based on `ec888b0`. It changes no deployment settings and does not publish a release.

**Fixed** means the reported behavior has an implementation change; **Improved** means a usability cost was reduced without claiming it disappears in every document; **Clarified** means the existing behavior is intentional and is now explained; **Partial** identifies a remaining product feature, not a completed fix.

| Finding | Status | Result and limits |
| --- | --- | --- |
| F01 — import support and parser errors | Partial | Native backup import explains accepted formats and rejects PDF/Word with a useful message. Broken JSON has a readable error. PDF/DOCX converters remain unimplemented. Valid native backups without a filename extension remain accepted. |
| F02 — horizontal cartouche composition | Clarified | The inspector explains that orientation arranges whole groups; signs within each group retain their quadrat composition. No flattening of logical words was introduced. |
| F03 — oval “Horus Falcon” | Fixed | The legacy catalogue ID now uses the real falcon PNG and its matching silhouette/facing. Existing embedded snapshots are preserved; reselect the catalogue artwork to replace an old embedded oval. |
| F04 — Egyptian numeral cells total zero | Fixed | Pure numeral text cells, including the keyboard's precomposed two-to-nine stroke signs, participate in references and aggregate formulas. Mixed ordinary text remains nonnumeric. |
| F05 — unreadable formula failure | Fixed | Python preserves the actual calculation error in geometry. The table inspector lists cell addresses and reasons; erroneous canvas cells have a distinct background and accessible error labels. |
| F06 — table settings hidden behind move handle | Fixed | The persistent context bar offers Table settings after selecting a cell; movement is no longer the discovery route for editing table structure. |
| F07 — narrow insert sheets | Improved | Large desktops receive a 520px inspector, larger cell/artwork regions and a larger embedded keyboard. Bounded inner scrolling remains for large tables and the full sign repertoire. |
| F08 — wrapping a large register fails | Fixed | The canonical wrap operation grows the new parent to include existing child registers and its grid margins. It preserves identities and rejects an impossible outer-height constraint atomically. |
| F09 — invalid local relationship choices | Fixed | Word sources offer Label/Speech/Description; graphical sources offer Attached/Contained. Canonical validation remains authoritative. |
| F10 — link distance only explained after failure | Fixed | Graphical picking explains the proximity constraint before selection and dims distant targets. Text links retain their deferred Adjust placement. |
| F11 — inconsistent duplicate relationship forms | Fixed | Shared visual controls are primary. Coordinate forms are explicitly advanced; source-specific kinds and saved anchors synchronize with canonical revisions. |
| F12 — long coordinate decimals | Fixed | Percentages display to two decimal places, with matching input steps. Stored anchors keep their original precision. |
| F13 — stale screen status | Fixed | Status updates target the active screen; returning to Documents resets its status. Document-only composition feedback resets on open. |
| F14 — artwork names become IDs after reopening | Fixed | Rendered controls use embedded artwork names before catalogue names or IDs. Portable documents do not acquire an external catalogue dependency. |
| F15 — generic local image label | Fixed | Scoped rendering resolves the owning image's filename. Normalized imported-image names remain bounded to 120 characters. |
| F16 — only Fit Height available | Fixed | Papyrus zoom includes 100%, Fit Height, Fit Width, 150% and 200%. Fit Height remains the initial choice. |
| F17 — moving papyrus during reflow | Improved | The reading edge stays anchored instead of centering changing paper widths. Canonical reflow and existing scroll preservation remain; changing geometry can still move individual objects. |
| F18 — keyboard covers desktop work | Improved | Large-desktop keyboard opening reserves canvas space above it; writing-target visibility logic remains active. Smaller viewports retain their existing floating keyboard behavior. |
| F19 — narrow desktop Format | Improved | Large desktops receive a 360px inspector, wrapping labels and a five-column insertion row. Long advanced inspectors still scroll. |
| F20 — repeated panel reopening | Improved | Adjust and local image/artwork changes keep Format available; the context bar retains the selected scope and direct editing action. Explicit canvas placement and outside dismissal still close panels. |
| F21 — Undo/Redo only in Format | Fixed | Desktop history buttons are always in the header. Existing shortcuts and phone Format actions remain. |
| F22 — unclear buffered word insertion | Fixed | The keyboard explains choosing signs and then choosing a spelling to insert. Typing still never commits automatically. |
| F23 — Suggestions Off unclear | Fixed | The toggle explains that Off disables dictionary candidates while the exact spelling remains the insertion action. |
| F24 — Backspace scope unclear | Fixed | The keyboard explains that Backspace removes pending signs; selected document text uses document deletion. |
| F25 — no sign search | Fixed | Main and embedded keyboards search installed signs across groups by code, assigned identity, available name and conventional reading. The pinned keyboard still owns prediction. |
| F26 — Other only Unicode codepoints | Fixed | Other keys also display their assigned Gardiner-style identities, generated from Unicode character names. Unicode codes remain searchable. |
| F27 — no uniliteral readings | Fixed | Curated uniliteral keys display conventional sign readings. These display labels do not change stored text or claim word pronunciation. |
| F28 — unidentified word candidates | Partial | Candidates show source/evidence context, lemma identity where available, sign readings when supported and the source reference in the tooltip. The installed corpus lacks word glosses/full lexical transliteration; those are not fabricated. |
| F29 — long candidate strip | Partial | The strip shows a spelling count and identifying metadata; Off isolates the entered spelling. Dedicated candidate filtering/navigation remains unimplemented. |
| F30 — cannot save selected word | Fixed | A single selected document word can be saved to My Words without recomposing it. An active pending spelling takes precedence. |
| F31 — wrong personal-edit input label | Fixed | Personal editing uses the glyph keyboard instead of a dialog labelled Document name. The context explicitly identifies My Words. |
| F32 — no glyph input for personal editing | Fixed | Edit loads the existing spelling into the same keyboard; choosing a candidate saves the replacement. Cancel/Escape exits without inserting document text. |
| F33 — repeated save ambiguous | Fixed | Saving an existing personal spelling reports that it is already present. Duplicate storage entries are not created. |
| F34 — local artwork uses a dropdown | Fixed | Local artwork reuses the main searchable thumbnail renderer, including its no-results message. Insertion still uses the canonical scoped transaction. |
| F35 — local editing context disappears | Fixed | A persistent scope path and Exit register action remain outside panels. Root drag capture cannot take local input/link placement; consumed visual picks suppress a synthesized double-click that would open the target inspector. |
| F36 — register identity and grammar | Fixed | Context shows register positions through the scope path, scoped item labels use names and counts, and singular item grammar is correct. |
| F37 — abbreviated embedded tabs | Fixed | Both keyboards use Unilaterals, Bilaterals, Trilaterals and Other. |
| F38 — invalid hex silent | Fixed | Invalid values show a visible alert and retain the last applied color. Valid selection clears the error. |
| F39 — solid color spectrum unclear | Clarified | The native color input is labelled Open the color picker. Its appearance still follows the browser's native control. |
| F40 — Mixed selection with no selection | Fixed | An empty heading selection says Select text; Mixed selection is reserved for actual mixed roles. |
| F41 — one-option font/style selectors | Clarified | They are labelled Current font/Current style and disabled as readouts. No unsupported fonts or invented historical profiles were added. |
| F42 — missing global direction selector | Clarified | The current scope's derived writing direction is visible. A global override remains intentionally absent under the approved semantic contract. |
| F43 — similar art/image icons | Fixed | Egyptian artwork has a distinct figure icon; personal images retain the picture icon. |
| F44 — desktop “Tap” copy | Fixed | Visible first-use and placement messages use Choose/Select wording that works for pointer and touch input. |
| F45 — vague Adjust feedback | Fixed | Format explains supported figure/text-link constraints and automatic pure-text flow. A persistent result distinguishes changed items from a no-op, with conflict review guidance. |
| F46 — immediate personal deletion | Fixed | Removal requires a named confirmation explaining that dictionary deletion has no Undo and does not remove document text. Cancel preserves the spelling. |
| F47 — empty artwork search unexplained | Fixed | Both artwork grids show a no-results message. |
| F48 — blank loading surface | Fixed | Document opening shows a loading overlay with busy state until the first canonical writing surface is painted. |

## Validation

The Python suite contains 207 passing tests, including five regressions for numeral references, meaningful formula errors, large-register wrapping, atomic overflow refusal and the falcon catalogue. Two display lookup regressions verify curated identity precedence and Unicode lookup. The desktop browser regression covers both Chromium and WebKit at 1920×1080 using the normal UI. Existing mobile/tablet suites cover saved documents, clipboard/history, touch entry, geometry, visual links, contours, import/export and recovery.

Browser acceptance must finish on the final commit before this change is treated as release-ready. A passing source build or unit suite alone does not establish visual acceptance. The remaining F01/F28/F29 product gaps stay open. Improvements above are not claimed as universal fixes for arbitrarily large documents.

### Release acceptance follow-up
The 207 Python tests and 15 of 16 browser suites passed at e4c79f4, including the new desktop scenarios in Chromium and WebKit. Release-update acceptance failed at the offline-readiness assertion before the disconnected restart. The corrected Horus Falcon catalogue aliases now share a single physical PNG, exposing duplicate paths in the generated offline manifest. The publisher now emits each physical asset once, preserving both catalogue identities; the worker rejects malformed duplicate-path inventories before opening a candidate cache. Regression checks cover publication aliases, the actual packaged manifest and previous-release preservation. The existing browser readiness and disconnected-restart assertions remain mandatory. Final acceptance is pending on the revised commit.

### Author-directed rollback
The author explicitly rejected visible phonetic sign readings, sign/word search and additional header Undo/Redo controls. These are removed, not merely hidden. The original glyph groups, dictionary suggestion strip, personal dictionary, Format history and keyboard shortcuts remain. The permanent import note was also removed; validation on an unsupported file remains.
