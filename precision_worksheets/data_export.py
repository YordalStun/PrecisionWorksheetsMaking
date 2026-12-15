"""Everything the app knows, in one JSON file - e.g. to hand to an AI assistant to help plan
groups and next steps. Only what the app stores is included (first names, year groups, words and
results)."""

from __future__ import annotations

import datetime
import json

from . import db
from .data.word_lists import TIERS, TIERS_BY_KEY

ABOUT = (
    "Precision Worksheet Maker data export. One entry per child. word_lists: the order of each "
    "tier's words. For each child: summary (as on the progress report), this_week (practice + known "
    "words on the next sheet), words (per tier: known, and learning words with times seen/correct and "
    "current correct streak - 3 correct in a row = known), assessments (known-words tests, oldest "
    "first), sessions (oldest first; each recorded practice session with every word's result: 1 = read correctly), "
    "games (word arcade scores, oldest first)."
)


def _rows(rows) -> list[dict]:
    return [dict(r) for r in rows]


def child_record(conn, child_id: int) -> dict:
    child = db.get_child(conn, child_id)
    summary = db.progress_summary(conn, child_id)
    tier_key = child["current_tier"]
    n_practice, n_known = db.word_counts(child)
    words = {}
    for row in conn.execute("SELECT DISTINCT tier FROM word_state WHERE child_id = ?", (child_id,)):
        tier = row["tier"]
        states = db.get_word_states(conn, child_id, tier)
        words[tier] = {
            "known": [s.word for s in states if s.status == db.STATUS_KNOWN],
            "learning": [{"word": s.word, "times_seen": s.times_seen, "times_correct": s.times_correct,
                          "correct_streak": s.correct_streak} for s in states if s.status != db.STATUS_KNOWN],
        }
    sessions = []
    for s in reversed(db.get_sessions(conn, child_id)):  # oldest first
        rec = {k: s[k] for k in ("date", "tier", "time_seconds", "correct_count", "error_count", "notes")}
        rec["words"] = {w["word"]: int(w["correct"]) for w in db.get_session_words(conn, s["id"])}
        sessions.append(rec)
    return {
        "name": child["name"],
        "year_group": child["year_group"] or "",
        "word_list": TIERS_BY_KEY[tier_key].label,
        "word_list_key": tier_key,
        "added": child["created_at"],
        "summary": {
            "known_at_first_assessment": summary["known_at_start"],
            "known_now": len(summary["known_now"]),
            "word_list_size": summary["tier_total"],
            "learned_through_practice": summary["learned"],
            "words_practised": len(summary["practised"]),
            "practice_sessions": summary["sessions"],
        },
        "this_week": {"words": db.week_words(conn, child_id), "practice_count": n_practice, "known_count": n_known},
        "words": words,
        "assessments": [{"date": a["date"], "kind": a["kind"], "word_list": a["tier"], "known": a["known"],
                         "new_since_previous": a["gained"]} for a in summary["assessments"]],
        "sessions": sessions,
        "games": [{k: g[k] for k in ("date", "game", "score", "metric")} for g in reversed(db.get_game_scores(conn, child_id))],
    }


def export_all(conn) -> dict:
    return {
        "about": ABOUT,
        "exported": datetime.datetime.now().isoformat(timespec="seconds"),
        "word_lists": {t.key: {"label": t.label, "words": list(t.words)} for t in TIERS},
        "children": [child_record(conn, c["id"]) for c in db.list_children(conn)],
    }


def export_all_json(conn, path: str) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(export_all(conn), f, ensure_ascii=False, indent=1)
