# MdwNfr UI/UX — active contract

MdwNfr is a touch-first, local hieroglyphic document editor, not a desktop
publishing suite. The document is the canvas; Python owns its geometry.

- **Documents:** Google Docs-inspired mobile browser: compact header without actions, sticky sort/view controls with a text Import action (not a share-style icon), paired floating Trash (left) and New (right) buttons, compact list rows and responsive grid with metadata below the thumbnail, phone bottom-sheet document actions, anchored tablet menu and full-screen Trash. System light/dark preference applies to the library, not to its white thumbnails. First screen; list by default on phones, grid on tablets; either view is selectable and persisted locally with the sort preference. Floating + creates and opens a unique Untitled document. Tap a file to open and record Last Opened (not Last Modified). Pin/Unpin, Rename, Export and Delete are contextual actions. Pinned files always appear first alphabetically; others sort by name or descending Last Opened. Every thumbnail is white with a centered gold Y3 (𓏞), never a content preview. Names are unique across Documents and Trash, ignoring case, surrounding whitespace and NFC-equivalent Unicode; conflicting imports require a new name. Trash restores one or multiple files with their original names and pin/open metadata, or empties atomically after confirmation; no automatic purge.
- **Editor:** one selected object/word at a time or a defined multi-word
  selection; contextual Edit/Copy/Delete actions appear only when relevant.
- **Format:** font catalog, Egyptian colors, undo/redo, papyrus height and historical style. No manual font size, bold, global direction, margins or grid-count controls. Register insertion is a fifth Insert command. Existing composition tools remain during the transition to the semantic contract in FORMAT_SEMANTIC_CONTRACT.md.
- **Insert:** artwork and images retain on-page drafts. Table insertion asks only for the initial row and column counts. Cartouche insertion immediately creates a vertical enclosure in the writing stream. Tap a cell or cartouche word to write or edit using the sole application keyboard. The selected cell exposes row and column actions, and existing formulas remain editable through Format.
- **Keyboard:** four groups (Unilaterals, Bilaterals, Trilaterals and Other)
  share one spelling strip and a persistent numeral row. Landscape phones
  place numerals beside the group buttons to leave room for signs.
  Suggestions On shows your spelling first and adds dictionary matches.
  Tap the toggle to lock the strip to your spelling. Tap again to unlock.
  The preference survives reopening. Only tapping a spelling commits it.
  Backspace in the open keyboard removes one pending sign.
  Tab moves between strips. Arrows, Home, End, Page Up and Page Down
  move within a strip. Enter or Space activates the focused button.
  The movable launcher retains reliable tap versus drag behavior.
- **Object manipulation:** use on-page gestures and 44px handles with the
  quarter-column silhouette clearance contract. No UI-only wrap decisions. Every image has one exact 256×256 opacity mask; old row-envelope approximations are not supported.
- **Trash:** Select all toggles the full selection. Escape cancels permanent
  deletion. A restore or purge checks the displayed deletion against storage,
  even if another tab restored and deleted the same revision again.
- **Share:** Copy and Share send text. Export saves the editable document
  including artwork. Printing projects a snapshot onto A4, A3 or A2 paper
  in either orientation and leaves the document revision unchanged.
- **Offline:** a complete Pyodide/font/lexicon installation is required.
  No account or remote user-document storage exists.

Test touch, cancellation, revision conflicts, nested text entry, keyboard
placement and compact/full geometry parity on phone (375/390 px) and tablet
(1024 px) widths using Chromium and WebKit.

Writing containers are content-fitted, not manually resized. Existing document backups retain their stored data, but legacy explicit table widths no longer control rendering.

Current safety UI: Documents has Import/Export and recoverable Trash; local-only
snapshots are not an external backup. Phone editing defaults to readable zoom,
with horizontally scrollable numerals, a preserved keyboard launcher position,
and a taller nested-text sheet. These are viewport controls, not additional layout
or compatibility engines.

The main keyboard has one spelling-candidate strip and two controls only (Suggestions and Backspace). No duplicate composer, Clear or Done. Choosing a candidate is the sole keyboard word-commit action. Keyboard and Format use outside-tap dismissal with no dedicated close buttons; their launchers and shortcuts open rather than toggle. The editor has no Pages panel or page thumbnails: each document is a continuous papyrus. Paper sizes and sheet division belong to print/export only. Personal vocabulary management is in Format. Explicit contextual actions that enter a separate canvas-placement or Insert workflow still transition out of their inspector.
