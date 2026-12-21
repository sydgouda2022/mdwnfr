"""JSON RPC boundary shared by native tests and browser Pyodide bridge."""
from __future__ import annotations
import json
from copy import deepcopy
from .document import new_document, transaction, assert_document, fresh_id, portable_document
from .geometry import default_style_profile, document_grid, draft_styles
from .layout import LayoutSession, layout_document, validate_linked_geometry
from .printing import print_plan
from .session import DocumentSession
from .layout_sync import LayoutDocumentSession


_layout_session = LayoutSession()
_document_session = DocumentSession()
_layout_document_session = LayoutDocumentSession()

def _discard_legacy_overlays(document: dict) -> None:
    """Drop obsolete overlap metadata when importing older saved documents."""
    def clean(items):
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("Invalid document item")
            if item.get("type")=="word":
                item.pop("overlays",None)
            elif item.get("type") in ("cartouche","register"):
                clean(item.get("items",[]))
    clean(document.get("items",[]))


def handle(request: dict, *, _from_json: bool = False) -> dict:
    global _document_session, _layout_document_session, _layout_session
    name=request.get("method")
    if name=="session_close":
        # Each worker owns its sessions. Drop the editable document and its
        # history, the revision mirror, and any temporary insert preview.
        _document_session = DocumentSession()
        _layout_document_session = LayoutDocumentSession()
        _layout_session = LayoutSession()
        return {"closed": True}
    if name=="session_open":
        _discard_legacy_overlays(request["document"])
        from .figures import LANDMARKS
        from .name_rules import CATALOG
        return {**_document_session.open(request["document"], _from_json=_from_json),
                "draft_styles": draft_styles(), "cartouche_names": CATALOG,
                "figure_digests": {key:row[0] for key,row in LANDMARKS.items()}}
    if name=="title_shapes":
        from .quadrat import compose_cached
        words = request['words']
        if not isinstance(words, list) or len(words) > 96:
            raise ValueError("Invalid title batch")
        return {"shapes": [compose_cached(list(w), 10).payload()
                           if isinstance(w, str) and 1 <= len(w) <= 8
                           and all(0x13000 <= ord(c) <= 0x1342f for c in w)
                           else None for w in words]}
    if name=="validate_name_rules":
        from .name_rules import validate_rules
        validate_rules(request["rules"])
        return {"valid":True}
    if name=="session_edit":
        return _document_session.edit(request["action"])
    if name=="session_section":
        # A bounded projection for typing while the independent layout worker
        # is busy. Never expose a slice as an editable or savable session.
        doc = _document_session.document
        if (not doc or doc['id'] != request['document_id'] or
                doc['revision'] != request['revision']):
            raise ValueError('Stale editing section')
        focus = request['focus']
        if type(focus) is not int or not 0 <= focus <= len(doc['items']):
            raise ValueError('Invalid editing position')
        if doc['surface'] != 'papyrus' or doc.get('relations'):
            raise ValueError('Section requires an independent papyrus stream')
        # Keep the first section stable when typing near its start. Near
        # the end, include the final item even for an append at EOF.
        count = 384
        start = 0 if focus < count-32 else min(focus-count//2, len(doc['items'])-count)
        start = max(0, start)
        items = doc['items'][start:start+count]
        page = layout_document({**doc, 'items': items})['pages'][0]
        return {'document_id': doc['id'], 'revision': doc['revision'],
                'start': start, 'page': page}
    if name=="session_history":
        return _document_session.history(request["direction"])
    if name=="word_xml":
        from .external_import import word_xml
        return {"xml":word_xml(request["data"])}
    if name=="convert_document":
        from .external_import import convert
        document = handle({"method":"new","name":request["name"]})["document"]
        return {"document":convert(document,request)}
    if name=="new":
        document = new_document(request.get("name","Untitled"), surface="papyrus")
        document["style_profile"] = default_style_profile()
        document["relations"] = []
        return {"document":document}
    if name=="papyrus_grid":
        document=request["document"]
        assert_document(document)
        grid=document_grid(document)
        return {"grid":{"height_mm":grid.height_mm,"rows":grid.rows,"unit_mm":grid.unit_mm}}
    if name=="portable_document":
        return {"document":portable_document(request["document"],request.get("resources",{}))}
    if name=="import_document":
        # Strict current-schema import: reuse the canonical document validator.
        incoming=request["document"]
        assert_document(incoming)
        restored=deepcopy(incoming)
        _discard_legacy_overlays(restored)
        restored["id"]=fresh_id()
        restored["revision"]=0
        restored["name"]=(incoming["name"][:109]+" (imported)")[:120]
        assert_document(restored)
        validate_linked_geometry(None,restored)
        return {"document":restored}
    if name=="transact":
        _discard_legacy_overlays(request["document"])
        return {"document":transaction(request["document"],request["action"])}
    if name=="layout_checkpoint":
        return {"snapshot": _layout_document_session.checkpoint(
            request["document_id"], request["revision"])}
    if name=="layout_resume":
        _discard_legacy_overlays(request["document"])
        return _layout_document_session.resume(request["document"], request["snapshot"])
    if name=="layout_open":
        _discard_legacy_overlays(request["document"])
        return _layout_document_session.open(request["document"], request.get("metrics"),
                                             request.get("summary_only", False))
    if name=="layout_sync":
        return _layout_document_session.sync(request["document_id"], request["base_revision"],
                                             request["changes"], request.get("metrics"),
                                             request.get("summary_only", False))
    if name=="layout_columns":
        return _layout_document_session.columns(request["document_id"],
            request["revision"], request["index"], request["start"], request["limit"], request.get("window_token"))
    if name=="layout_page":
        return _layout_document_session.page(request["document_id"],
                                             request["revision"], request["index"])
    if name=="print_layout":
        document=request["document"]
        assert_document(document)
        return {"print":print_plan(layout_document(document),request.get("paper","A4"),
                                   request.get("orientation","landscape"))}
    if name=="layout":
        _discard_legacy_overlays(request["document"])
        layout, stats = _layout_session.calculate(request["document"], request.get("metrics"))
        return {"layout": layout, "layout_stats": stats}
    raise ValueError(f"Unknown RPC: {name}")


def handle_json(payload: str, opening_json: str | None = None) -> str:
    try:
        request = json.loads(payload)
        if opening_json is not None:
            if request.get("method") not in ("session_open", "layout_open", "layout_resume"):
                raise ValueError("Unexpected opening snapshot")
            document = json.loads(opening_json)
            if not isinstance(document, dict) or request["document"] != {
                    "id": document["id"], "revision": document["revision"]}:
                raise ValueError("Opening snapshot does not match document")
            request["document"] = document
        return json.dumps({"ok":True,**handle(request, _from_json=True)},ensure_ascii=False)
    except (KeyError, TypeError, ValueError) as exc:
        return json.dumps({"ok":False,"error":str(exc),"type":type(exc).__name__},ensure_ascii=False)
