# Composing a scene

Select a measured drawing and open Format. **Keep size** is the default.
Choose a body scale in local grid squares and a placement, then press
**Adjust**. Choosing a scale records intent. Adjust commits the resulting
geometry and captions together. Undo once to restore the scene with those
choices still pending. Undo the earlier Format edits to remove the choices.

When at least two independent calibrated figures are available in the active
writing area, **Format → Group figures** lists them in reading order. Select
any subset (or Select all), set a shared body scale and placement, and confirm.
The selected figures' individual choices are replaced together in one undoable
transaction. Then press Adjust. Unselected figures keep their choices, even when
they depict the same person. The list is limited to the current document or
entered Level. Figures linked to another owner still use the individual controls.
The size of a figure is independent of its narrative rank.

A manual resize cancels the request. A vertical drag releases the line
while keeping the chosen scale. Horizontal movement and facing edits keep
the line. Existing artwork without a request keeps its original sizing
rules. A level uses its own height, style, direction and relationships.

## Evidence and limits

[UCL Digital Egypt, construction of formal compositions](https://www.ucl.ac.uk/museums-static/digitalegypt/art/artgrids.html)
describes figure construction. Its examples include unfinished scenes and
later grids drawn over completed work. Count, purpose and anatomical endpoint
all matter.

| Count | Context and measurement | Current use |
| --- | --- | --- |
| 18 | Middle Kingdom examples measure a standing body from soles to hairline. The seated comparison uses 14. | The 18/14 ratio gives a provisional standing equivalent for the seated drawings. |
| 20 | The Amarna system changes the proportions of a standing figure. | No Amarna preset. The application's existing 20-row writing grid is a separate engineering choice. |
| 21 | The Twenty-fifth Dynasty system uses the upper eyelid as its upper endpoint. | No automatic conversion to a hairline or writing grid. |

The examples do not establish manuscript row counts. The working Middle
Kingdom draft and its unruled variant share the existing grid and rubric
behavior. The two saved style IDs differ in column ruling only. They keep
direction and margins in the enclosing document or level. Root height
edits derive symmetric 6% margins capped at 80 mm. Levels derive a one-unit
margin capped at 80 mm. A rubric temporarily paints the word red and leaves
its original color intact. Caption facing follows the resolved artwork flip.
See [the Format contract](FORMAT_SEMANTIC_CONTRACT.md) for the ruling
evidence, heading behavior and the exceptions for anchored writing.

These are provisional product choices. Independent review of the drawings,
placement lines, heading conventions and period profiles is outstanding.
Changing style is explicit and reversible. The selector leaves legacy,
custom and unprofiled snapshots alone.

## Measurement record, version 1

The coordinates below are estimates from visual inspection of the original
480-pixel PNGs in web/artwork. Count down from the top. The upper boundary
uses the visible forehead or headdress edge as a hairline proxy. The eye
coordinate is the drawn eye center. The ground is the sole, above a plinth where present. Baked-in crowns, staffs and seats stay in the same image.
The body calculation excludes their extra height.
The 49 available calibrations below are drawing-specific estimates, including
41 added after the original eight. Complex, kneeling, composite or nonhuman
drawings and those without legible anatomical anchors remain uncalibrated.
These coordinates do not establish historical rules or certify the accuracy
of the artwork.

| Drawing | Pose | Upper boundary | Eye | Ground |
| --- | --- | ---: | ---: | ---: |
| Amun | standing | 149 | 156 | 477 |
| Amun-Ra | standing | 89 | 100 | 477 |
| Amunet | standing | 98 | 105 | 477 |
| Anput | standing | 108 | 115 | 477 |
| Anuket | standing | 104 | 111 | 477 |
| Atum | standing | 89 | 99 | 477 |
| Bastet | standing | 90 | 101 | 477 |
| Bat | standing | 98 | 105 | 477 |
| Geb | standing | 67 | 76 | 477 |
| Hapi — With Offerings | standing | 95 | 103 | 477 |
| Hathor | standing | 96 | 105 | 474 |
| Hathor — Horned Form | standing | 125 | 131 | 477 |
| Hathor — Mistress of the West | standing | 98 | 105 | 477 |
| Horus — Falcon-Headed Form | standing | 80 | 91 | 477 |
| Imhotep | standing | 31 | 42 | 477 |
| Isis | standing | 88 | 102 | 477 |
| Khnum | standing | 25 | 34 | 475 |
| Khonsu | standing | 80 | 87 | 444 |
| Khonsu — Falcon Form | standing | 86 | 99 | 477 |
| Maahes | standing | 47 | 57 | 477 |
| Maat | standing | 84 | 98 | 477 |
| Maat — Alternate Form | standing | 73 | 80 | 477 |
| Menhit | standing | 91 | 100 | 477 |
| Min | standing | 136 | 141 | 450 |
| Montu | standing | 139 | 151 | 477 |
| Mut | standing | 100 | 108 | 477 |
| Nefertem — Lion-Headed | standing | 88 | 99 | 477 |
| Nefertum | standing | 100 | 108 | 477 |
| Neith | standing | 99 | 105 | 477 |
| Nekhbet — Woman Form | standing | 100 | 108 | 477 |
| Neper | standing | 27 | 37 | 477 |
| Nephthys | standing | 85 | 92 | 477 |
| Nut | standing | 63 | 70 | 477 |
| Osiris | standing | 79 | 90 | 460 |
| Osiris — Black Form | seated | 121 | 131 | 474 |
| Pakhet | standing | 93 | 103 | 477 |
| Ptah | standing | 26 | 38 | 477 |
| Ptah–Tatenen–Osiris | seated | 106 | 114 | 433 |
| Satis | standing | 91 | 98 | 477 |
| Sekhmet | standing | 74 | 85 | 477 |
| Serket | standing | 81 | 88 | 477 |
| Set | standing | 56 | 66 | 477 |
| Shu | standing | 118 | 126 | 477 |
| Sobek | standing | 122 | 129 | 477 |
| Tatenen | standing | 117 | 124 | 477 |
| Tefnut | standing | 93 | 100 | 477 |
| Tefnut — Seated | seated | 93 | 103 | 476 |
| Thoth | standing | 8 | 18 | 475 |
| Wosret | standing | 138 | 145 | 477 |

The [profile registry](../core/mdwnfr/figures.py) pins the PNG digest for
each row. The portable snapshot's actual PNG hash must match. Preserve
the version 1 registry when adding a revision. Files store the normalized
measurements, version, digest, choice of 4, 6 or 8 squares, and placement
inside the optional stage.adjust record. Six squares in the default document
give a 90 mm standing equivalent. Four give 60 mm. Rank has no effect.

Ground leaves one local unit under the sole for the drawing's bottom edge.
Platform lifts the sole one more unit. Eye line uses 40% of the usable
height. Free uses ordinary placement. A figure attached to another owner
needs Free because the relationship already defines its position. Separately
attached props keep their relative anchors. Only unlocked dependents with
follow_owner_scale enabled inherit the owner's scale factor.

## Transaction and tests

The compositor works from inner levels outward. Within each scope it sizes
requested figures, resolves pending and conflicting captions, flows text and
checks the result against the frame. The fixed_size flag continues to forbid
silent fitting, including after an explicit size request. If the result cannot
fit, the command fails without changing the document or either history stack.
The receipt lists IDs of changed figures, followers and link sources and
separates unchanged protected and unmeasured artwork by scope path.
A repeat without a change leaves the revision untouched.

[Engine tests](../qa/test_figure_composition.py) exercise both reading
directions, 42 equal figures, all 49 calibrated drawings together at a shared
body scale with ground, platform and eye alignment, seated and crowned figures,
a larger central figure, smaller attendant, fixed captive,
speaker and annotated object. The role tests use geometric stand-ins.
The annotation keeps a safe, explicit anchor outside the protected silhouette.
The suite covers import, print planning, nested styles, failed child rollback,
manual overrides, layout replay and undo. [Browser tests](../qa/test_figure_browser.mjs)
exercise the controls and rendered bounds. Authentic judge, king, servant
and captive drawings and independent visual approval of the seven scenes
remain open. The group controls are also exercised in a Level across browser
engines, with the main document kept outside the selection.
