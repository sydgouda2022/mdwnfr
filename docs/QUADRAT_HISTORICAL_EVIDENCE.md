# Quadrat composition: historical evidence and implementation boundary

## Scope

MdwNfr's first automatic compositor covers simple tabulation and one explicitly selected stacking operation. It does not attempt to reproduce the full range of Egyptian scribal composition. A geometry class is descriptive; it is not a historical instruction to group a sign in a particular way.

## Evidence

### 1. Four basic sign shapes

Polis describes four basic shapes relative to a virtual square (quadrat): tall-and-broad/full, tall-and-narrow, low-and-broad, and low-and-narrow. The categories are useful for describing the available space, but real inscriptions vary sign size to fit the line. He explicitly notes that V28 (the twisted wick) can stand alone in a column.

Reference: Stéphane Polis, “The Functions and Toposyntax of Ancient Egyptian Hieroglyphs,” Signata 9 (2018), pp. 294–295. DOI: https://doi.org/10.4000/signata.1920. Open PDF: https://files01.core.ac.uk/download/pdf/213636039.pdf.

### 2. Simple tabulation

Polis describes horizontal and vertical tabulation as the most common way of grouping signs across periods and corpora. Tabulation is used to organize signs of different shapes in the available writing space. The examples from the Ramesses II temple at Abydos include 16 groups with 14 distinct tabular organizations. This is direct evidence that the possible arrangements are varied; it is not evidence for a single universal rule such as “every wide sign must take two small companions.”

The reference also states that quadrats are not mandatory: a sign that already fills the available line or column can stand alone.

Reference: Polis 2018, pp. 296–297 and 315–318, especially Figs. 2–3 and 15–19.

### 3. Stacking is not ordinary tabulation

Polis distinguishes stacking from tabulation. Stacking means superimposing one sign or group over another. It is attested from the Third Dynasty, becomes frequent from the Middle Kingdom, and is commonly used to combine tall-narrow and low-broad signs without scaling them down. The tall/broad order can alternate and is not linguistically meaningful. Most examples are centered, but low and high transverse patterns also occur; their placement can be motivated by avoiding interference between meaningful iconic details.

Concrete examples include the Red Chapel of Hatshepsut at Karnak (KIU 1409, line 1) and the Annals of Thutmose III at Karnak (KIU 3475, line 18; KIU 3479, line 9).

Reference: Polis 2018, pp. 322–323, Figs. 27–28.

### 4. Operations deliberately outside the first automatic scope

Polis separately discusses insertion, connecting, combining, and kerning. These operations can interact with tabulation and stacking, but they require different geometric and sometimes iconographic constraints. They must not be silently approximated by the simple tabulation templates.

Reference: Polis 2018, pp. 315–326, §§3.1–3.5.

## Current implementation boundary

The compositor supports single signs, horizontal and vertical groups,
compact grids, and tall signs with companions. It also recognizes selected
pairs from the [Unicode Egyptian hieroglyph examples](https://www.unicode.org/versions/Unicode16.0.0/core-spec/chapter-11/).

- The D36 and V28 pair uses coincident centers and standalone dimensions.
  The pinned kEH_Cat order determines which sign is drawn in front. The
  logical word and its symbol identities retain their original order.
- F4 with X1, I10 with A1 and D17 with X1 are eligible for corner
  insertion. Each fitting attempt checks the full guest rectangle against
  64 host outline bands, reserving a tenth of the column as clearance.
  G25 with X1 falls back to ordinary grouping when clearance is insufficient.
- These are automatic interpretations of neighboring signs. Arbitrary
  overlay groups, manual z-order, offset overlays and transcription of
  Unicode formatting controls remain outside this implementation.

## Acceptance rule

Every new automatic pattern must have (1) a cited historical example, (2) an explicit reading-order rule, (3) measured two-dimensional geometry and silhouette clearance, (4) deterministic candidate scoring, and (5) fixtures covering RTL and LTR without changing symbol identity or natural aspect ratio.