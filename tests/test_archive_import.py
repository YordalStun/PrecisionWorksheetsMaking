import json
import os
import tempfile
import unittest
import zipfile

from precision_worksheets import db
from precision_worksheets.archive_import import load_archive, plan_import, run_import
from precision_worksheets.data.word_lists import FIRST_100, TIERS_BY_KEY

Y34 = list(TIERS_BY_KEY["year34"].words)


def archive():
    return {
        "children": [
            {"child": "Sam", "year_group": "2", "on_word_list": "First 100 high-frequency words"},
            {"child": "Kane", "year_group": "", "on_word_list": "Year 3 and 4 common exception words"},
            {"child": "Harry", "year_group": "", "on_word_list": "None (paper sheets only)"},
        ],
        "known_words_now": {"Kane": Y34[:100], "Sam": list(FIRST_100[:50])},
        "checklists": {"Kane": {"year34_wrong": Y34[95:], "year34_not_marked": []}},
        "word_status": {"Harry": {"learned": {"the": "Summer 2026"}, "already": ["and", "told"], "still_learning": ["oh"]}},
        "words_read_wrong": [{"child": "Sam", "date": "2026-06-01", "words_read_wrong": "said x2, of"}],
        "sessions": [
            {"child": "Sam", "date": "2026-06-01", "score_out_of_20": 17, "errors": 3, "seconds": "",
             "words": "said, of, I, a, to", "note": "", "source": "Paper: scan.pdf p1"},
            {"child": "Sam", "date": "Thu (undated)", "score_out_of_20": 12, "errors": 8, "seconds": "",
             "words": "said, of, I, a, to", "note": "said?", "source": "Paper: scan.pdf p1"},
            {"child": "Sam", "date": "2026-11-09", "score_out_of_20": 18, "errors": 2, "seconds": 60,
             "words": "said, I, of, a, that", "note": "", "source": "App (Precision Worksheet Maker)"},
            {"child": "Kane", "date": "2026-11-26", "score_out_of_20": 20, "errors": 0, "seconds": 30,
             "words": ", ".join(Y34[95:100]), "note": "", "source": "Paper: scan2.pdf p3"},
            {"child": "Kane", "date": "2026-12-01", "score_out_of_20": 14, "errors": 6, "seconds": 41,
             "words": ", ".join(Y34[100:105]), "note": "", "source": "Spreadsheet: Kane.xlsx"},
            {"child": "Harry", "date": "2026-05-12", "score_out_of_20": 20, "errors": 0, "seconds": "",
             "words": "the, and, told, oh, a", "note": "", "source": "Paper: h.pdf p1"},
        ],
    }


class TestArchiveImport(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        self.sam = db.add_child(self.conn, "Sam", "Year 2", "first100", set(FIRST_100[:40]))
        words = db.week_words(self.conn, self.sam)
        db.record_session(self.conn, self.sam, "09/11/2026", [(w, True) for w in words])

    def rows(self, table):
        return {r[0]: tuple(r) for r in self.conn.execute(f"SELECT * FROM {table}")}

    def test_adds_without_changing_anything_already_there(self):
        before = {t: self.rows(t) for t in ("children", "word_state", "assessments", "sessions", "session_words")}
        plan = plan_import(self.conn, archive())
        self.assertEqual([c.name for c in plan.new_children], ["Kane", "Harry"])
        self.assertEqual(plan.existing, ["Sam"])
        self.assertEqual(plan.from_app, 1)
        done = run_import(self.conn, plan)
        self.assertEqual(done["sessions"], 5)
        for table, rows in before.items():
            now = self.rows(table)
            for key, row in rows.items():
                self.assertEqual(now[key], row, table)
        # Sam: known words unchanged (still 40 from the app, not the archive's 50), paper sessions added
        self.assertEqual(len(db.known_words(self.conn, self.sam, "first100")), 40)
        notes = [s["notes"] for s in db.get_sessions(self.conn, self.sam)]
        self.assertEqual(sum(n.startswith("[archive]") for n in notes), 2)
        june = [s for s in db.get_sessions(self.conn, self.sam) if s["date"] == "01/06/2026"][0]
        results = {w["word"]: w["correct"] for w in db.get_session_words(self.conn, june["id"])}
        self.assertEqual(results, {"said": 0, "of": 0, "I": 1, "a": 1, "to": 1})
        undated = [s for s in db.get_sessions(self.conn, self.sam) if s["date"] == "Thu (undated)"][0]
        self.assertEqual(db.get_session_words(self.conn, undated["id"]), [])  # only a score on that sheet
        self.assertIn("words: said, of, I, a, to", undated["notes"])

    def test_new_children_get_their_list_checklist_and_known_words(self):
        run_import(self.conn, plan_import(self.conn, archive()))
        kids = {c["name"]: c for c in db.list_children(self.conn)}
        kane = kids["Kane"]
        self.assertEqual(kane["current_tier"], "year34")
        self.assertEqual(len(db.known_words(self.conn, kane["id"], "year34")), 100)
        data = db.progress_summary(self.conn, kane["id"])
        self.assertEqual(data["known_at_start"], 95)  # the checklist
        self.assertEqual(len(data["known_now"]), 100)
        # the set he's still on carries on (tried once, 14/20 - no word-level marks, so no tries counted)
        self.assertEqual(data["sessions"], 2)
        harry = kids["Harry"]
        self.assertEqual(harry["current_tier"], "first100")
        self.assertEqual(set(db.known_words(self.conn, harry["id"], "first100")), {"the", "and"})

    def test_running_twice_adds_nothing_more(self):
        run_import(self.conn, plan_import(self.conn, archive()))
        again = plan_import(self.conn, archive())
        self.assertEqual(again.new_children, [])
        self.assertEqual(again.sessions, [])
        self.assertEqual(again.already_imported, 5)

    def test_reads_the_zip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "Precision_teaching_archive.zip")
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("ai/precision_teaching_data.json", json.dumps(archive()))
                z.writestr("README.txt", "hello")
            self.assertEqual(len(load_archive(path)["sessions"]), 6)
            bad = os.path.join(tmp, "other.zip")
            with zipfile.ZipFile(bad, "w") as z:
                z.writestr("x.txt", "x")
            with self.assertRaises(ValueError):
                load_archive(bad)

    def test_sessions_sort_by_real_date(self):
        run_import(self.conn, plan_import(self.conn, archive()))
        dates = [s["date"] for s in db.get_sessions(self.conn, self.sam)]
        self.assertEqual(dates, ["09/11/2026", "01/06/2026", "Thu (undated)"])


if __name__ == "__main__":
    unittest.main()
