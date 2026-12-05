# Canonical keyboard integration

The only sign/lexicon/prediction authority is the independently maintained
headless Hieroglyphic Keyboard API under `web/vendor/hieroglyphic/`.
The vendored source and single Unicode corpus are pinned by
`keyboard-lock.json`, with the browser release pin created by the build.

`web/app.js` owns the user interface, while
`web/keyboard-prediction-worker.mjs` consumes the headless prediction API.
The app preserves the three curated sign groups (uniliteral, biliteral,
triliteral) and adds an Other page for every remaining glyph with a verified
outline in the installed font. Other-page entries are identified only by
Unicode code point when no reviewed Gardiner label exists; no sign name or
phonetic value is inferred. Together, the curated catalog and Other page cover
all 1,072 installed-font glyphs. A persistent 15-key Egyptian numeral strip
remains above the sign pages. All glyph input contexts must share
one key-layout implementation; a separate prediction engine is prohibited.
The keyboard has no independent application or network service.

The editor owns all document object IDs, revisions, geometry and persistence.
Changes to the dictionary require reviewing both the API version and checksum,
then testing with Chromium and WebKit before publication.

The main keyboard displays exactly one horizontally scrollable candidate strip. Its first candidate is the exact typed spelling; only a candidate click commits a word. Suggestions Off disables prediction and leaves that single candidate. Backspace removes one sign. There is no secondary compose field, Clear, Done, or expanded suggestion screen. All bounded API candidates appear in the same strip. Personal-word management remains in Format, not the keyboard. Four category tabs and 15 numerals retain the shared sign-key renderer; responsive column counts make sign targets square and at least 44 CSS px high. Opening an already visible panel is idempotent; tapping outside dismisses the keyboard, Format or Pages without committing text. An outside canvas tap with an active draft dismisses without altering its writing target; a subsequent deliberate selection may change that target. Contextual Insert and placement workflows retain their explicit transitions to the canvas.
