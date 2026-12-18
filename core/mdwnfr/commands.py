"""Shared command families for document editing, reversible history and worker deltas.

Names here describe how edits are replayed. Level permissions are a separate,
explicit allowlist in document.py.
"""

DOCUMENT_PROPERTIES = (
    "name", "direction", "surface", "font_size_pt", "papyrus_height_mm",
    "margins_mm", "style_profile", "relations", "cartouche_rules",
)
PROPERTY_EDITS = ("set_document", "resolve_linked_text", "adjust_pending_links")
INSERTIONS = (
    "insert_word", "insert_existing", "insert_clipart", "insert_image",
    "insert_table", "insert_cartouche", "insert_register",
)
TABLE_CHANGES = (
    "set_table_cell", "table_insert_row", "table_delete_row",
    "table_insert_column", "table_delete_column", "set_table_width",
)
TABLE_EDITS = ("edit_table_words", *TABLE_CHANGES, "set_table_spec", "replace_table")
CARTOUCHE_EDITS = ("edit_cartouche_words", "set_cartouche_orientation", "set_cartouche_words", "replace_cartouche")
REGISTER_EDITS = ("replace_register", "append_register_word", "edit_register")
ITEM_UPDATES = (
    "replace_signs", "set_word_style", "set_clipart", "set_image", "set_nested_position",
    *TABLE_EDITS, *CARTOUCHE_EDITS, *REGISTER_EDITS,
)
RELOCATIONS = ("relocate_clipart", "relocate_image", "relocate_nested")
