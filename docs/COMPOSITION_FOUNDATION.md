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
