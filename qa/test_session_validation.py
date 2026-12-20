"""Guard incremental validation against the public full-document validator."""
from copy import deepcopy
import unittest
from unittest.mock import patch

from mdwnfr.document import (
    DocumentError, RevisionConflict, cartouche, clipart, new_document,
    register, table, transaction, validate_word_record, word,
)
from mdwnfr.document_model import validated_ids
from mdwnfr.layout_sync import _apply_delta_in_place
from mdwnfr.session import DocumentSession


class SessionValidation(unittest.TestCase):
    def setUp(self):
        self.session = DocumentSession()
        self.doc = new_document(surface="papyrus")
        self.doc["items"] = [word(["𓅓"]), word(["𓏏"])]
        self.session.open(self.doc)

    def check(self, action):
        mirror = deepcopy(self.session.document)
        if isinstance(action, str):
            receipt = self.session.history(action)
        else:
            receipt = self.session.edit(action)
        _apply_delta_in_place(mirror, receipt["change"], receipt["revision"])
        self.assertEqual(self.session.document, mirror)
        self.assertEqual(self.session._ids, validated_ids(mirror))
        if self.session._positions is not None:
            self.assertEqual(self.session._positions, {o["id"]: i for i, o in enumerate(mirror["items"])})
        return receipt

    def reject(self, action, error=DocumentError):
        s = self.session
        snapshot = deepcopy((s.document, s._ids, s.undo, s.redo))
        with self.assertRaises(error):
            s.edit(action)
        self.assertEqual(snapshot, (s.document, s._ids, s.undo, s.redo))

    def test_long_roll_validates_only_inserted_words(self):
        self.doc["items"] = [word(["𓅓"]) for _ in range(5000)]
        self.session.open(self.doc)
        with patch("mdwnfr.document_model.validate_word_record", wraps=validate_word_record) as check:
            for _ in range(30):
                self.session.edit(dict(op="insert_word", signs=["𓅓"], name_defaults={}))
        self.assertEqual(check.call_count, 30)
        self.assertEqual(self.session._ids, validated_ids(self.session.document))

    def test_tail_edit_undo_redo_do_not_scan_prior_records(self):
        class EarlierWord(dict):
            locked = False

            def __getitem__(self, key):
                if self.locked and key == "id":
                    raise AssertionError("Searched an earlier word")
                return super().__getitem__(key)

            def get(self, key, default=None):
                if self.locked and key == "id":
                    raise AssertionError("Scanned IDs during replay")
                return super().get(key, default)

        earlier = EarlierWord(word(["𓅓"]))
        # Automatic name detection may inspect the preceding 31 words.
        context = [word(["𓅓"]) for _ in range(32)]
        self.session.open({**self.doc, "items": [earlier, *context]})
        EarlierWord.locked = True
        item = self.session.edit(dict(op="insert_word", signs=["𓏏"]))["change"]["objects"][0]
        self.session.edit(dict(op="replace_signs", id=item["id"], signs=["𓅓"], name_defaults={}))
        for direction in ("undo", "undo", "redo", "redo"):
            self.session.history(direction)
        EarlierWord.locked = False
        self.assertEqual(self.session._ids, validated_ids(self.session.document))
        self.reject(dict(op="insert_existing", object=earlier))
        with self.assertRaises(DocumentError):
            transaction(self.session.document, dict(op="insert_existing", object=earlier))

    def test_position_hints_follow_identity_across_edits_and_moves(self):
        target = self.doc["items"][0]["id"]
        self.check(dict(op="insert_word", index=0, signs=["𓏏"]))
        # An insertion shifts earlier positions. The stale hint must not
        # redirect the selection, even in the standalone transaction API.
        edit = dict(op="replace_signs", id=target, index=0, signs=["𓇋"], name_defaults={})
        expected = transaction(self.session.document, edit)
        result = self.check(edit)
        self.assertEqual(result["change"]["updates"][0]["index"], 1)
        self.assertEqual(self.session.document["items"][1]["signs"], expected["items"][1]["signs"])
        self.check(dict(op="move", id=target, index=0))
        self.check(dict(op="set_word_style", id=target, index=2, color="#abc"))
        self.assertEqual(self.session.document["items"][0]["color"], "#abc")
        self.check("undo")
        self.check("undo")
        self.check("redo")
        self.check(dict(op="delete", id=target, index=1))
        self.check("undo")
        self.assertEqual(self.session.document["items"][0]["id"], target)
        self.reject(dict(op="delete", id="missing", index=0))

    def test_global_identity_collisions_and_failed_redo_branch(self):
        grid = table(1, 1)
        nested = word(["𓇋"])
        cell = grid["rows"][0][0]
        cell["items"] = [nested]
        self.doc["items"].append(register(140, items=[grid]))
        self.session.open(self.doc)
        self.check(dict(op="insert_word", signs=["𓏏"]))
        self.check("undo")
        a, b, level = self.doc["items"]
        for conflict in (a["id"], b["symbol_ids"][0], level["id"], grid["id"],
                         cell["id"], nested["id"], nested["symbol_ids"][0]):
            self.reject(dict(op="replace_signs", id=a["id"], signs=["𓅓"], symbol_ids=[conflict]))
        self.reject(dict(op="insert_word", signs=["𓏏"], color="bad"))
        self.reject(dict(op="insert_word", signs=["𓏏"], lexicon_ref="x"*513))
        self.reject(dict(op="insert_word", signs=["𓏏"], base_revision=0), RevisionConflict)
        self.check("redo")

    def test_reused_ids_are_legal_only_in_the_removed_range(self):
        first, second = self.doc["items"]
        frame = cartouche()
        frame["items"] = [first]
        action = dict(op="splice", index=0, delete_count=1, fresh_ids=False, objects=[frame])
        expected = transaction(self.doc, action)
        self.check(action)
        self.assertEqual(self.session.document, expected)
        self.reject(dict(action, objects=[second]))
        self.reject(dict(action, objects=[first, first]))
        self.check("undo")
        self.check("redo")
        self.check(dict(op="delete", id=frame["id"]))
        self.check(dict(op="insert_existing", object=first))
        self.check("undo")
        self.check("undo")

    def test_reopen_and_public_validation_stay_isolated(self):
        self.doc["items"][0]["color"] = "broken"
        answer = self.check(dict(op="insert_word", signs=["𓏏"]))
        answer["change"]["objects"][0]["signs"].clear()
        self.assertEqual(self.session.document["items"][-1]["signs"], ["𓏏"])
        with self.assertRaises(DocumentError):
            transaction(self.doc, dict(op="insert_word", signs=["𓏏"]))
        with self.assertRaises(DocumentError):
            self.session.open(self.doc)
        self.check("undo")
        self.session.open(new_document())
        self.check(dict(op="insert_existing", object=self.doc["items"][1]))
        self.assertFalse(self.session.redo)

    def test_first_geometry_check_and_failed_nested_replacement(self):
        self.session.open({**new_document(), "items": [dict(clipart("bennu", 300), fixed_size=True)]})
        self.reject(dict(op="insert_word", signs=["𓏏"]))
        level = register(80, items=[word(["𓏏"])])
        self.doc["items"].append(level)
        self.session.open(self.doc)
        self.check(dict(op="insert_word", signs=["𓏏"]))
        bad = deepcopy(level)
        bad["items"][0]["symbol_ids"] = self.doc["items"][0]["symbol_ids"]
        self.reject(dict(op="replace_register", id=level["id"], object=bad))
        self.reject(dict(op="replace_register", id=level["id"], object=dict(level, height_mm=500)))
        self.check(dict(op="append_register_word", id=level["id"], signs=["𓇋"]))
        self.check("undo")
        self.check("redo")

    def test_relationships_and_metadata_force_full_checks(self):
        label = self.doc["items"][0]
        art = clipart("bennu", 40)
        self.check(dict(op="insert_existing", object=art))
        link = dict(source_id=label["id"], target_id=art["id"], kind="label",
                    anchor={"x": .5, "y": 0}, pending=True)
        self.check(dict(op="set_document", relations=[link]))
        self.check(dict(op="replace_signs", id=label["id"], signs=["𓇋"]))
        self.reject(dict(op="splice", index=0, delete_count=1, objects=[], relations=[link]))
        self.check(dict(op="delete", id=label["id"]))
        self.assertEqual(self.session.document["relations"], [])
        self.check("undo")
        self.assertEqual(self.session.document["relations"], [link])
        self.check("redo")
