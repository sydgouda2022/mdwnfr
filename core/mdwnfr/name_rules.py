"""Match whole committed spellings before the session records a single reversible edit."""
from __future__ import annotations

from . import edit_stream
from .document_types import DocumentError, MAX_ATOMIC_OBJECTS, validate_signs, word
from .document_model import cartouche

# Keep each spelling independently configurable. See FORMAT_SEMANTIC_CONTRACT.md.
NAMES = (
    ("Tutankhamun", "King", "𓇋𓏠𓈖𓏏𓅱𓏏𓋹", "𓇋𓏠𓈖𓅱𓏏𓏏𓋹", "𓇋𓏠𓈖𓅱𓏏𓏏𓋹𓋾𓉺𓇓"),
    ("Nebkheperure · Tutankhamun", "King", "𓇳𓆣𓏥𓎟"),
    ("Sneferu", "King", "𓋴𓄤𓆑𓂋"),
    ("Khufu", "King", "𓐍𓅱𓆑𓅱"),
    ("Khafre", "King", "𓇳𓈍𓆑"),
    ("Menkaure", "King", "𓇳𓏠𓂓𓂓𓂓"),
    ("Kheperkare · Senusret I", "King", "𓇳𓆣𓂓"),
    ("Maatkare · Hatshepsut", "King", "𓇳𓁦𓂓"),
    ("Menkheperre · Thutmose III", "King", "𓇳𓏠𓆣"),
    ("Nebmaatre · Amenhotep III", "King", "𓇳𓁦𓎟"),
    ("Neferkheperure · Akhenaten", "King", "𓇳𓄤𓆣𓏥", "𓇳𓄤𓆣𓇳𓏥𓌡𓈖"),
    ("Menmaatre · Seti I", "King", "𓇳𓏠𓁦"),
    ("Ramesses II", "King", "𓇳𓄟𓋴𓋴𓇋𓏠𓈖𓌸", "𓇳𓄊𓁦𓍉𓈖𓇳"),
    ("Ramesses III", "King", "𓇳𓄊𓁦𓇋𓏠𓈖𓌸"),
    # Abydos list, cartouches 59–74. Keep this witness separate from variants.
    ("Sehetepibre · Amenemhat I", "King", "𓇳𓋴𓊵𓏏𓊪𓄣"),
    ("Nubkaure · Amenemhat II", "King", "𓇳𓋞𓂓𓂓𓂓"),
    ("Khakheperre · Senusret II", "King", "𓇳𓈍𓆣"),
    ("Khakaure · Senusret III", "King", "𓇳𓈍𓂓𓂓𓂓"),
    ("Nimaatre · Amenemhat III", "King", "𓇳𓈖𓌶𓂝𓏏"),
    ("Maakherure · Amenemhat IV", "King", "𓇳𓌷𓂝𓊤𓅱"),
    ("Nebpehtire · Ahmose I", "King", "𓇳𓎟𓄇𓏏𓏏"),
    ("Djeserkare · Amenhotep I", "King", "𓇳𓂦𓂓"),
    ("Aakheperkare · Thutmose I", "King", "𓇳𓉻𓆣𓂓"),
    ("Aakheperenre · Thutmose II", "King", "𓇳𓉻𓆣𓈖"),
    ("Aakheperure · Amenhotep II", "King", "𓇳𓉻𓆣𓏥"),
    ("Menkheperure · Thutmose IV", "King", "𓇳𓏠𓆣𓏥"),
    ("Djeserkheperure Setepenre · Horemheb", "King", "𓇳𓂦𓆣𓏥𓍉𓇳𓈖"),
    ("Nefertiti", "Queen", "𓄤𓏏𓇋𓂻𓏏"),
    ("Nefertari", "Queen", "𓅐𓏏𓄤𓇋𓏏𓂋𓏭"),
    ("Cleopatra", "Queen", "𓎡𓃭𓇋𓅱𓊪𓄿𓏏𓂋𓄿"),
    ("Neferure", "Royal exception", "𓇳𓄤𓄤𓄤𓁐"),
    ("Amun", "Deity", "𓇋𓏠𓈖", "𓇋𓏠𓈖𓀭", "𓇋𓏠𓈖𓅆"),
    ("Amun-Ra", "Deity", "𓇋𓏠𓈖𓇳"),
    ("Osiris", "Deity", "𓊨𓁹", "𓊨𓁹𓀭"),
    ("Horus", "Deity", "𓅃𓅆", "𓅃𓀭"),
    ("Anubis", "Deity", "𓇋𓈖𓊪𓅱", "𓇋𓈖𓊪𓅱𓁢", "𓇋𓈖𓊪𓅱𓃣"),
    ("Aten", "Deity", "𓇋𓏏𓈖𓇳", "𓇋𓏏𓈖𓇳𓅆"),
)
CATALOG = {s: {"name": name, "kind": kind, "enabled": kind != "Deity"}
           for name, kind, *forms in NAMES for s in forms}
MAX_SIGNS = 32


def validate_rules(rules):
    if rules is None:
        return
    if not isinstance(rules, dict) or set(rules) - {"enabled", "entries"}:
        raise DocumentError("Invalid cartouche settings")
    entries = rules.get("entries", {})
    if type(rules.get("enabled", True)) is not bool or not isinstance(entries, dict) or len(entries) > 500:
        raise DocumentError("Use up to 500 cartouche preferences per list")
    for spelling, entry in entries.items():
        if (not isinstance(spelling, str) or not 1 <= len(spelling) <= MAX_SIGNS
                or "𓍹" in spelling or "𓍺" in spelling):
            raise DocumentError("Use 1–32 signs without cartouche marks")
        validate_signs(list(spelling))
        if (not isinstance(entry, dict) or set(entry) != {"name", "enabled"}
                or type(entry["enabled"]) is not bool or not isinstance(entry["name"], str)
                or not entry["name"].strip() or len(entry["name"]) > 80):
            raise DocumentError("Invalid personal cartouche name")


def _extendable(obj):
    return (obj["type"] == "cartouche" and obj.get("auto_name") is True
            and obj["orientation"] == "vertical"
            and not any(obj.get(k) for k in ("x_offset_mm", "y_align", "enclosure_padding_mm")))


def _matches(items, first, rules, protected, paste):
    """Return longest matches crossing a committed word boundary in this edit."""
    prefixes = {s[:i] for s in rules for i in range(1, len(s)+1)}
    parts = []
    in_frame = False
    for i, obj in enumerate(items):
        part = ""
        if not isinstance(obj, dict) or "type" not in obj:
            raise DocumentError("Invalid clipboard object")
        linked = not (paste and i >= first) and obj.get("id") in protected
        if not linked and not obj.get("heading"):
            if obj["type"] == "word":
                spelling = "".join(validate_signs(obj.get("signs")))
                if "𓍹" in spelling or "𓍺" in spelling:
                    in_frame = spelling.rfind("𓍹") > spelling.rfind("𓍺")
                elif not in_frame:
                    part = spelling
            elif i < first and _extendable(obj):
                part = "".join("".join(w["signs"]) for w in obj["items"])
        parts.append(part)
    i = 0
    while i < len(items):
        key, best = "", None
        for j in range(i, len(items)):
            if not parts[j]:
                break
            key += parts[j]
            if key not in prefixes:
                break
            if j >= first and key in rules:
                best = (j+1, rules[key]["enabled"])
        if not best:
            i += 1
            continue
        end, enabled = best
        # A disabled full name still protects its embedded names.
        if enabled or any(obj["type"] == "cartouche" for obj in items[i:end]):
            yield i, end, enabled
        i = end


def _plan(scope, command, rules):
    items = scope["items"]
    op = command["op"]
    protected = {r[k] for r in scope.get("relations") or [] for k in ("source_id", "target_id")}
    if op == "enclose_names":
        start, removed, incoming = 0, len(items), items
    elif op == "insert_word":
        start, removed = command.get("index", len(items)), 0
        incoming = [word(command["signs"], command.get("color", "#192433"),
                         command.get("bold", False), command.get("lexicon_ref"))]
    elif op == "replace_signs":
        start = next((i for i, o in enumerate(items) if o["id"] == command["id"]), -1)
        if start < 0 or command["id"] in protected:
            return command, 0
        removed, incoming = 1, [items[start]]
        edit_stream.edit_item(scope, {"items": incoming}, command)
    elif op == "splice" and command.get("objects") and command.get("fresh_ids", True):
        start, removed = command["index"], command["delete_count"]
        incoming = command["objects"]
        if not isinstance(incoming, list) or len(incoming) > MAX_ATOMIC_OBJECTS:
            raise DocumentError("Invalid clipboard range")
    else:
        return command, 0
    if (type(start) is not int or type(removed) is not int or start < 0
            or removed < 0 or start+removed > len(items)):
        raise DocumentError("Invalid writing range")
    # Look back only far enough to finish a name across consecutive commits.
    left = start
    while left and start-left < MAX_SIGNS-1:
        previous = items[left-1]
        if previous["type"] != "word" and not _extendable(previous):
            break
        left -= 1
    window = items[left:start] + incoming
    first = start-left
    matches = list(_matches(window, first, rules, protected, op == "splice"))
    if not matches:
        return command, 0
    if op == "splice":
        window[first:] = [edit_stream._copy_object_with_new_ids(o) for o in incoming]
    begin, stop = min(first, matches[0][0]), len(window)
    if op == "enclose_names":
        begin, stop = matches[0][0], matches[-1][1]
        removed = stop-begin
    else:
        removed += first-begin
    output, checked = [], set()
    cursor, count = begin, 0
    for i, end, enabled in matches:
        output.extend(window[cursor:i])
        words = [w for obj in window[i:end] for w in
                 ([obj] if obj["type"] == "word" else obj["items"])]
        if enabled:
            frame = cartouche()
            frame.update(items=words, auto_name=True)
            # Levels already preflight their local geometry in transaction.
            form = tuple("".join(w["signs"]) for w in words)
            if "surface" in scope and form not in checked:
                from .layout import layout_document
                layout_document({**scope, "items": [frame], "relations": []})
                checked.add(form)
            output.append(frame)
            count += 1
        else:
            output.extend(words)
        cursor = end
    output.extend(window[cursor:stop])
    return {"op": "splice", "index": left+begin, "delete_count": removed,
            "objects": output, "fresh_ids": False}, count


def plan_input(document, action):
    """Return a canonical command so undo, redo and layout replay use the exact same IDs."""
    defaults = action.get("name_defaults") or {}
    validate_rules(defaults)
    local = document.get("cartouche_rules") or {}
    enabled = local.get("enabled", defaults.get("enabled", True))
    rules = {**CATALOG, **defaults.get("entries", {}), **local.get("entries", {})}
    scope, command, path = document, action, []
    if action["op"] == "edit_register":
        path, command = action["path"], action["command"]
        if (not isinstance(path, list) or not path or path[0] != action.get("id")
                or not isinstance(command, dict) or "base_revision" in command):
            raise DocumentError("Invalid local writing command")
    elif action["op"] == "append_register_word":
        path, command = [action["id"]], {**action, "op": "insert_word"}
    for ident in path:
        scope = next((o for o in scope["items"] if o["id"] == ident and o["type"] == "register"), None)
        if scope is None:
            raise DocumentError("Writing level no longer exists")
    result, count = _plan(scope, command, rules) if enabled else (command, 0)
    if command["op"] == "enclose_names" and not count:
        return None, 0
    if result is command:
        return action, 0
    if path:
        result = {"op": "edit_register", "path": path, "id": path[0], "command": result}
    return result, count
