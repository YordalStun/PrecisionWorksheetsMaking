"""Brings the precision teaching archive (paper sheets, tracker spreadsheets and checklists, as
collected in "Precision_teaching_archive_*.zip" -> ai/precision_teaching_data.json) into the app.

It only ADDS: children already in the app keep their known words, tests and sessions exactly as
they are - the archive's paper and spreadsheet sessions are added to their history (marked
"[archive]"). Children who aren't in the app yet are added with their word list, their checklist
as the first test and the archive's known words now. Running it again adds nothing twice.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import zipfile
from dataclasses import dataclass, field
from datetime import datetime

from . import db
from .data.word_lists import TIERS_BY_KEY
from .tracking import STATUS_LEARNING

MARK = "[archive]"
CHECKLIST_DATE = "02/11/2026"  # the Year 3/4 checklists are undated; the archive takes them as just before 02/11/2026

KIND_START = "checklist (from archive)"
KIND_PAPER = "paper records (from archive)"


def load_archive(path: str) -> dict:
    """The archive's data, from the .zip or straight from precision_teaching_data.json."""
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            names = [n for n in z.namelist() if n.replace("\\", "/").endswith("precision_teaching_data.json")]
            if not names:
                raise ValueError("This zip doesn't contain precision_teaching_data.json.")
            data = json.loads(z.read(names[0]).decode("utf-8-sig"))
    else:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    if not isinstance(data, dict) or "children" not in data or "sessions" not in data:
        raise ValueError("This isn't a precision teaching archive (no children or sessions in it).")
    return data


def tier_for(list_name: str) -> str | None:
    name = (list_name or "").lower()
    if "first 100" in name:
        return "first100"
    if "next 200" in name:
        return "next200"
    if "year 3" in name:
        return "year34"
    return None


def uk_date(value: str) -> str:
    """2026-06-01 -> 01/06/2026; anything else ("Thu (undated)") is kept as written."""
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", (value or "").strip())
    return f"{m[3]}/{m[2]}/{m[1]}" if m else (value or "").strip() or "undated"


def _int(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _wrong_words(text: str) -> list[str]:
    """"all x4, were x4" / "not, that" -> ["all", "were"] / ["not", "that"]."""
    out = []
    for part in (text or "").split(","):
        word = re.sub(r"\s+x\d+$", "", part.strip())
        if word:
            out.append(word)
    return out


@dataclass
class PlannedSession:
    child: str
    date: str
    seconds: int | None
    score: int | None
    errors: int | None
    notes: str
    results: list[tuple[str, bool]]  # empty when the sheet doesn't say which words were wrong


@dataclass
class NewChild:
    name: str
    year_group: str
    tier: str
    known_now: list[str]
    start: list[str] | None  # the checklist, if there is one
    start_date: str
    note: str = ""


@dataclass
class ImportPlan:
    new_children: list[NewChild] = field(default_factory=list)
    sessions: list[PlannedSession] = field(default_factory=list)
    existing: list[str] = field(default_factory=list)  # archive children already in the app
    already_imported: int = 0  # sessions skipped because an earlier import added them
    from_app: int = 0  # archive sessions that came from the app in the first place

    def sessions_for(self, names) -> int:
        names = set(names)
        return sum(1 for s in self.sessions if s.child in names)

    def describe(self) -> str:
        lines = []
        if self.new_children:
            lines.append(f"New children ({len(self.new_children)}): " + ", ".join(c.name for c in self.new_children)
                         + f" - with {self.sessions_for(c.name for c in self.new_children)} sessions")
        if self.existing:
            lines.append(f"Children already in the app ({len(self.existing)}): their known words and tests stay as "
                         f"they are; {self.sessions_for(self.existing)} paper/spreadsheet sessions are added to "
                         "their history")
        lines.append(f"Skipped: {self.from_app} sessions the app already has"
                     + (f", {self.already_imported} imported before" if self.already_imported else ""))
        return "\n".join(lines)


def plan_import(conn: sqlite3.Connection, data: dict) -> ImportPlan:
    plan = ImportPlan()
    app_children = {c["name"].strip().lower(): c for c in db.list_children(conn)}
    archive_children = {c["child"]: c for c in data.get("children", [])}
    known_now = data.get("known_words_now", {})
    checklists = data.get("checklists", {})
    status = data.get("word_status", {})

    for name, info in archive_children.items():
        if name.strip().lower() in app_children:
            plan.existing.append(name)
            continue
        tier = tier_for(info.get("on_word_list", ""))
        note = ""
        if tier is None:
            # paper sheets only, never checked against a list (Harrison): First 100, with the words read 20/20
            tier = "first100"
            ws = status.get(name, {})
            read = set(ws.get("learned", {})) | set(ws.get("already", []))
            words = [w for w in TIERS_BY_KEY[tier].words if w in read]
            note = "paper sheets only - no word-list check; known words = First 100 words read 20/20 on paper"
        else:
            in_list = set(TIERS_BY_KEY[tier].words)
            words = [w for w in TIERS_BY_KEY[tier].words if w in set(known_now.get(name, [])) & in_list]
        start = None
        cl = checklists.get(name)
        if cl and tier == "year34":
            missing = set(cl.get("year34_wrong", [])) | set(cl.get("year34_not_marked", []))
            start = [w for w in TIERS_BY_KEY[tier].words if w not in missing]
        plan.new_children.append(NewChild(name, str(info.get("year_group") or ""), tier, words, start,
                                          CHECKLIST_DATE, note))

    wrong = {}
    for w in data.get("words_read_wrong", []):
        wrong[(w.get("child"), w.get("date"))] = _wrong_words(w.get("words_read_wrong", ""))

    existing_notes = {}
    for row in conn.execute("SELECT c.name, s.date, s.notes FROM sessions s JOIN children c ON c.id = s.child_id"):
        existing_notes.setdefault(row["name"].strip().lower(), set()).add((row["date"], row["notes"] or ""))

    for s in data.get("sessions", []):
        source = str(s.get("source", ""))
        if source.startswith("App"):
            plan.from_app += 1
            continue
        name = s.get("child", "")
        if name not in archive_children:
            continue
        words = [w.strip() for w in str(s.get("words", "")).split(",") if w.strip()]
        score = _int(s.get("score_out_of_20"))
        bad = wrong.get((name, s.get("date")))
        if score == 20:
            results = [(w, True) for w in words]
        elif bad is not None and words:
            results = [(w, w not in bad) for w in words]
        else:
            results = []  # the sheet only has a score
        note = str(s.get("note") or "").strip()
        notes = f"{MARK} {source}" + (f" - {note}" if note else "")
        if not results and words:
            notes += f" | words: {', '.join(words)}"
        date = uk_date(str(s.get("date", "")))
        if (date, notes) in existing_notes.get(name.strip().lower(), set()):
            plan.already_imported += 1
            continue
        plan.sessions.append(PlannedSession(name, date, _int(s.get("seconds")), score, _int(s.get("errors")),
                                            notes, results))
    return plan


def backup_database(conn: sqlite3.Connection) -> str | None:
    """A copy of the database next to it, before anything is added. Returns its path."""
    row = conn.execute("PRAGMA database_list").fetchone()
    path = row["file"] if row is not None else ""
    if not path:
        return None  # an in-memory database (tests)
    stem, ext = os.path.splitext(path)
    target = f"{stem}.before-archive-import-{datetime.now():%Y%m%d-%H%M%S}{ext or '.sqlite'}"
    dest = sqlite3.connect(target)
    with dest:
        conn.backup(dest)
    dest.close()
    return target


def _sort_key(date: str):
    m = re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", date)
    return (m[3], m[2], m[1]) if m else ("0000", "00", "00")


def run_import(conn: sqlite3.Connection, plan: ImportPlan) -> dict:
    """Adds everything in the plan. Returns counts of what was added."""
    ids = {c["name"].strip().lower(): c["id"] for c in db.list_children(conn)}
    added_children = []
    now = datetime.now().isoformat(timespec="seconds")
    for c in plan.new_children:
        cur = conn.execute(
            "INSERT INTO children (name, year_group, current_tier, created_at) VALUES (?, ?, ?, ?)",
            (c.name, c.year_group, c.tier, now))
        cid = cur.lastrowid
        db._seed_tier(conn, cid, c.tier, set(c.known_now))
        if c.start is not None:
            conn.execute("INSERT INTO assessments (child_id, date, tier, kind, known_words) VALUES (?, ?, ?, ?, ?)",
                         (cid, c.start_date, c.tier, KIND_START, ",".join(c.start)))
        if c.start is None or set(c.start) != set(c.known_now):
            conn.execute("INSERT INTO assessments (child_id, date, tier, kind, known_words) VALUES (?, ?, ?, ?, ?)",
                         (cid, datetime.now().strftime("%d/%m/%Y"), c.tier, KIND_PAPER, ",".join(c.known_now)))
        ids[c.name.strip().lower()] = cid
        added_children.append(c.name)

    new_names = {c.name for c in plan.new_children}
    count = 0
    for s in sorted(plan.sessions, key=lambda s: _sort_key(s.date)):
        cid = ids.get(s.child.strip().lower())
        if cid is None:
            continue
        tier = db.get_child(conn, cid)["current_tier"]
        cur = conn.execute(
            "INSERT INTO sessions (child_id, date, tier, time_seconds, correct_count, error_count, notes, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (cid, s.date, tier, s.seconds, s.score, s.errors, s.notes, now))
        for word, ok in s.results:
            conn.execute("INSERT INTO session_words (session_id, word, correct) VALUES (?, ?, ?)",
                         (cur.lastrowid, word, 1 if ok else 0))
        count += 1
        if s.child in new_names:
            # new children: their words still being learned pick up the tries, so the app carries
            # on with the set they're on (known/learning is from the archive, not changed here)
            for word, ok in s.results:
                row = conn.execute("SELECT status, correct_streak FROM word_state WHERE child_id = ? AND tier = ? AND word = ?",
                                   (cid, tier, word)).fetchone()
                if row is None or row["status"] != STATUS_LEARNING:
                    continue
                conn.execute(
                    "UPDATE word_state SET times_seen = times_seen + 1, times_correct = times_correct + ?, "
                    "correct_streak = ?, last_result = ?, last_practiced = ? WHERE child_id = ? AND tier = ? AND word = ?",
                    (1 if ok else 0, min(2, row["correct_streak"] + 1) if ok else 0,
                     "correct" if ok else "incorrect", s.date, cid, tier, word))
    conn.commit()
    return {"children": added_children, "sessions": count}

