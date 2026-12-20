# MdwNfr UI/UX — active contract

MdwNfr is a touch-first, local hieroglyphic document editor, not a desktop
publishing suite. The document is the canvas; Python owns its geometry.

- **Documents:** Google Docs-inspired mobile browser: compact header without actions, sticky sort/view controls with a text Import action (not a share-style icon), paired floating Trash (left) and New (right) buttons, compact list rows and responsive grid with metadata below the thumbnail, phone bottom-sheet document actions, anchored tablet menu and full-screen Trash. System light/dark preference applies to the library, not to its white thumbnails. First screen; list by default on phones, grid on tablets; either view is selectable and persisted locally with the sort preference. Floating + creates and opens a unique Untitled document. Tap a file to open and record Last Opened (not Last Modified). Pin/Unpin, Rename, Export and Delete are contextual actions. Pinned files always appear first alphabetically; others sort by name or descending Last Opened. Every thumbnail is white with a centered gold Y3 (𓏞), never a content preview. Names are unique across Documents and Trash, ignoring case, surrounding whitespace and NFC-equivalent Unicode; conflicting imports require a new name. Trash restores one or multiple files with their original names and pin/open metadata, or empties atomically after confirmation; no automatic purge.
- **Editor:** one selected object/word at a time or a defined multi-word
  selection; contextual Edit/Copy/Delete actions appear only when relevant.
- **Format:** font catalog, Egyptian colors, undo/redo, papyrus height and historical style. No manual font size, bold, global direction, margins or grid-count controls. Register insertion is a fifth Insert command. Existing composition tools remain during the transition to the semantic contract in FORMAT_SEMANTIC_CONTRACT.md.
- **Insert:** artwork and images retain on-page drafts. Drag across the table picker to choose columns and rows. Select horizontal or vertical writing and confirm with Insert. Cartouche insertion immediately creates a vertical enclosure in the writing stream. Tap a cell or cartouche word to write or edit using the sole application keyboard. The selected cell exposes row and column actions, and existing formulas remain editable through Format.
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

## Tables

The grid supports up to 12 columns and 24 rows. Tap a square, drag past the
visible edge to reveal more squares, or focus the grid and use the arrow keys.
New tables use horizontal writing by default. Older tables keep their vertical
flow and original alignment. A cartouche always fits its own content.

The rounded end starts the name. The other end curves directly into a
full-width bar. The bar sits at the bottom in vertical writing and at the
reading end in horizontal documents. The frame includes the entire stroke,
so the bar stays inside the dividers. As the name grows, only the straight
sides lengthen. This applies to existing names, automatic names and print.

Tap a cell and use **Horizontal** or **Vertical** on the keyboard to change
the entire table. The column order follows the document or enclosing Level.
The same cells, signs and formulas remain in place when the writing changes.
The arrow buttons step between cells. **More** opens word commands and
shortcuts to add a row or column after the current one. **Rows & columns**
keeps the full set of structure and formula controls available in Format.

Drag the move grip above the table to reposition it and the diagonal grip
below the table to resize it. With a cell active, drag the horizontal or
vertical arrow grip to size its column or row. Horizontal text wraps at
complete sign groups. Rows grow to keep the signs visible at their original
size. Use **More → Auto fit** to clear custom sizes. Undo reverses one gesture.

## Keyboard shortcuts

Hold a glyph or Shift-click it to enlarge it. The star button in the preview
adds or removes a favorite. The star next to the numerals shows favorites and
the last 24 distinct signs used on this device. These shortcuts stay outside
the document and its exported backup. Tap the down arrow to hide the keyboard.

## Writing and selection

Tap a cell or cartouche to write with the app keyboard. Tap a word to load its
spelling, or choose Before or After for an insertion point. Previous and Next
step between positions. Extend includes the following word. Select all works
in the active cell, cartouche or Level. On a narrow screen, swipe the action row
to reach additional commands. A table also has Previous cell and Next cell.
To return to ordinary Level text choose Write word in the Level inspector.

The first candidate always preserves the spelling just entered. Lock suggestions
to hide alternatives. Page arrows appear when choices overflow. The strip also
supports swiping, Home, End, Page Up and Page Down. Only choosing a spelling
commits a word. Personal words are managed in Format.

## Import and recovery

Documents → Import offers three options. Each creates a fresh document after
validation and a unique-name check. Cancellation leaves the library untouched.

- **Editable backup** restores a current MdwNfr or JSON file up to 120 MiB.
  This is the format for saving and exchanging complete editable documents.
- **PDF pages** accepts unlocked PDFs up to 25 MiB and 24 pages. Pages are
  rendered onto white PNGs at 1500 pixels along the longer side. The total
  encoded image payload must fit 32 million characters. Images retain their
  orientation and can be moved like other embedded images. There is no OCR.
- **Word document** accepts DOCX up to 10 MiB with a main XML part up to
  8 MiB. Supported Unicode signs in body paragraphs and table text are joined
  across formatting runs. Whitespace and unsupported characters separate
  words. Review the skipped-character count before accepting. Headers,
  footnotes, drawings and original formatting are omitted. The limits are
  10,000 words, 50,000 signs and 256 signs per word. Save older DOC files as
  DOCX first.

Documents, Trash and recovery snapshots are local to the browser profile.
Export an editable backup before clearing website data or changing devices.
Print settings divide the continuous papyrus into sheets only for output.
