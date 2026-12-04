# Composition foundation — phase 1

This branch begins the agreed continuous-papyrus architecture without changing existing saved documents or deploying untested editor behavior.

Implemented:
- The authoring `new` RPC creates a 300 mm high RTL papyrus instead of A4.
- A shared square-grid primitive converts physical and local coordinates and derives independent child grids.
- `papyrus_grid` exposes derived geometry for the current papyrus height.
- Tests cover creation, height edits, local grids, validation, and opening previously saved A4 documents.

The 20-row engineering grid is provisional; it is not a historically attested universal rule. It does not yet control text layout. Existing physical margins and font size behavior are unchanged.

The lower-level factory still accepts all existing surfaces during the transition, so saved documents and explicit paper-layout tests remain valid. The Format surface picker, non-fit-height zoom options, and paper rendering remain in place pending a separate authoring/print split. No recursive register, linked-text, historical profile snapshot, or compositional Adjust engine is implemented by this commit. No document schema migration is performed.

Next: verify regression tests, separate print media from the logical document, introduce persisted style profiles, and integrate local grids into composition rather than adding independent rendering engines.

## Phase 2 — profile-backed geometry and print projection

- New authoring documents embed a provisional Middle Kingdom profile snapshot. Grid rows and the physical reference unit determine the live column geometry and divider thickness.
- Profile edits use the existing transaction, undo/redo and revisioned layout mirror. Imports retain their profile snapshots; unprofiled old documents are not silently rescaled.
- Format no longer selects paper sizes. Papyrus authoring is fit-height only, with height and grid-row controls. Fixed-paper files can still be opened as previously saved.
- A4/A3/A2 and orientation are print-only options. The print planner projects the complete canonical layout onto physical sheets, protects the horizontal extent of columns and existing art, and uses a uniform scale for all sheets. It does not reflow or alter the document.
- Browser printing renders a separate complete projection rather than the editor's virtualized viewport.
- This does not yet protect semantic linked-text groups (not yet implemented), support a continuous-roll printer, or provide complete historically researched profiles. The numeric profile is provisional, and old format support is temporary. Actual printer/browser page settings can override CSS media requests.

## Phase 3 — recursive registers and relationship records

Registers are editable nested logical streams with their own height, expandable minimum width, direction, style snapshot and optional visible border. The local document is projected using the existing Python compositor. Register creation, wrapping an existing selection, append-word, geometry edits and unwrapping are available through the current session and history; deep structural editing and direct nested-object gestures remain future work. A register is presently a protected solid rectangle in the parent flow. That restriction is **not** the final annotated-image rule: future linked ink composition must allow ordinary text in actual free regions of an illustration.

The root and each register can store validated scope-local relationship records with stable source/target IDs and normalized relative anchors. Copying a complete register remaps internal endpoints. Cross-scope links and multiple geometric owners are rejected; deletion of an endpoint requires unlinking first. The print projection protects linked top-level endpoints and complete registers. Relationship anchors are not yet applied to object placement; no automatic containment, speech placement or linked-text priority is claimed. The relationship editing interface remains to be added. A maximum nesting depth of 12 protects recursive processing; local margins use one grid unit capped at 80 mm to fit the existing margin validator.

Existing table/cartouche types remain supported during transition. The architecture is not yet the final three-type schema.

## Phase 4 — geometric semantic composition

A relationship tree is placed at its independent owner's stream anchor. Each source's upper-left anchor is expressed as a fraction of the direct owner's measured width and height in physical local coordinates, independent of reading direction. The root and all descendants are retained as separate canonical objects, painted in owner-before-dependent order, with linked words excluded from ordinary flow. The union silhouette conservatively reserves the actual image masks and linked glyph rectangles before subsequent ordinary text is composed. Unoccupied areas inside the group's bounding rectangle remain usable. The same code runs in every register. The compact layout retains detailed geometry only for linked columns, and print protects the entire group. Existing registered fields remain rectangular obstacles at their parent boundary.

The Format / Geometry / Link elements controls support selecting a target, creating/updating a link, editing relative percentages, and unlinking a selected source. Direct drag/resize handles on linked artwork are disabled in this initial implementation; artwork width/facing can still be edited in Format, and relative positions via the link controls. Links within a register work in the model/layout but nested source editing UI remains incomplete. The anchor describes the top-left of the source; no automatic anatomical alignment, hierarchy scaling, scene classification or intelligent label placement is implied. An oversized linked group is rejected by canonical transaction preflight, using the same compositor on changed linked members and affected register branches. Import checks linked geometry as well. This is a linked-group geometry check, not a guarantee of whole-document reflow feasibility for every possible edit. Labels currently inherit local text direction, not the owner's resolved facing. Full collision-free placement of multiple labels inside a group remains to be implemented.

## Phase 5 — explicit stage adjustment

New clip art receives editable semantic importance defaults (Amun / Amun-Ra 1, catalogue deities 2; no automatic inference for other categories). This is an application convention, not a universal historical hierarchy. Stage data separates role, importance, anatomical scale, body calibration, medium, ground/eye anchors, elevation and optional dependence on owner scale. No historical anatomical landmarks are guessed from a raster's full height. Users can calibrate each asset as a standing-equivalent body span relative to its image height, including values above 100% for seated poses, or leave it unmeasured.

The Adjust operation sizes calibrated figures in the explicit selection using a common reference body height in the local grid: image width = local grid unit × reference units × chosen scale / (body span × asset height/width). Importance never automatically changes size or sequence. Scale classes are editable engineering choices. Uncalibrated figures, ordinary words and independent animals/props keep their existing dimensions. Selected attached or contained props/animals may explicitly follow their selected owner's size factor; relative anchors are preserved. Ground and eye alignment use the root member's actual anchor even when a caption extends beyond its bounding box. Elevation is independent of scaling. An aligned/scaled artwork that does not fit fails preflight rather than silently shrinking. Linked sources cannot also request independent ground/eye alignment; use their relative anchor instead.

Stage / Adjust controls in Format / Geometry support single artwork properties, atomic save-and-adjust, and adjustment of a contiguous selected range or a selected register's immediate local stream. A single history transaction preserves object IDs. This is an initial explicit scene scope, not automatic scene recognition or a fully local incremental solver. No pose-specific catalogue calibrations, natural species-size database, automatic size-by-rank, water-line simulation, direct nested editing, or full-adjust profile switching is asserted. Changing the physical grid later does not automatically rescale stored artwork widths; rerun Adjust to apply the new grid. Medium is descriptive, not a forced position. The existing compositor still resolves external collisions and may move the artwork anchor horizontally. Existing intentional overlaps inside linked compositions remain allowed.

## Phase 6 — boundary-adaptive quadrats

Profile-backed papyri now use the natural whole-word quadrat first, and on a blocked origin try a bounded alternative of the incoming word or immediately preceding word. All alternatives come from the same canonical row constructors and preserve spelling, aspect ratios and sign IDs. The score counts affected signs, not translation of unchanged rows. When the incoming word cannot fit, the last word may legitimately expand at its original position. Collision checks use each actual candidate geometry; ordinary optical justification is capped at 25% of the normal gap per sign. Compact projection stores selected row-plan metadata so it replays the exact same geometry. Existing unprofiled or fixed-paper documents retain their original justification behavior during transition. The search is intentionally local and bounded, not a global optimum. Oversize words with no legal whole-word layout are still rejected rather than split across columns. This phase does not yet implement split-word fragments or global minimum-disruption incremental layout.

## Phase 7 — conservative local reflow

Fix adaptive projection metadata extraction. Continuous text-only papyri reuse a completed prefix of writing lanes, provided the next word used in the preceding boundary decision is also unchanged. The canonical compositor restarts at that word and recalculates coordinates and dividers. Both RTL and LTR and both compact and detailed projections are checked against full composition. A bounded cache stores independent local register geometry (content and metrics keyed, not parent position), and returns isolated copies. Large registers bypass it. Mixed root streams still use full placement recomposition; the cache preserves the internal geometry of unchanged small registers, but does not guarantee the same absolute positions or avoid reflow of all external columns. This is not yet complete automatic Local/Scene/Full Adjust dispatch.
