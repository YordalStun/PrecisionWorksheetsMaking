"""Word mastery rules and the weekly word-picking logic.

Mastery rule: a word needs 3 CONSECUTIVE correct reads to count as known.
A miss at any point - even on a word that was already known - resets its
streak to zero and drops it straight back into the practice pool, so a
word that's only been got right once or twice before a slip keeps coming
back until it's solid.
"""

from __future__ import annotations

import random
from difflib import SequenceMatcher
from dataclasses import dataclass

MASTERY_STREAK = 3

STATUS_LEARNING = "learning"
STATUS_KNOWN = "known"


@dataclass
class WordState:
    word: str
    status: str
    correct_streak: int
    times_seen: int
    times_correct: int


def apply_result(state: WordState, correct: bool) -> WordState:
    """Return the updated state for a word after one more read."""
    times_seen = state.times_seen + 1
    times_correct = state.times_correct + (1 if correct else 0)
    if correct:
        streak = state.correct_streak + 1
        status = STATUS_KNOWN if streak >= MASTERY_STREAK else STATUS_LEARNING
    else:
        streak = 0
        status = STATUS_LEARNING
    return WordState(state.word, status, streak, times_seen, times_correct)


NEW_WORD_WINDOW = 15


def look_alike(a: str, b: str) -> bool:
    """Words a beginning reader easily mixes up: the same start ("the"/"they"), or mostly the
    same letters ("said"/"sad", "went"/"want", "cat"/"hat")."""
    a, b = a.lower(), b.lower()
    if a == b:
        return True
    if len(a) >= 2 and len(b) >= 2 and a[:2] == b[:2]:
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.67


def spread_out(candidates: list[str], num_words: int, chosen: list[str] | None = None) -> list[str]:
    """Take up to `num_words` from `candidates` (in order), skipping look-alikes of words already
    picked - topped up with the skipped ones if there aren't enough different-looking words."""
    chosen = list(chosen or [])
    picks: list[str] = []
    for word in candidates:
        if len(picks) >= num_words:
            break
        if not any(look_alike(word, other) for other in chosen + picks):
            picks.append(word)
    for word in candidates:
        if len(picks) >= num_words:
            break
        if word not in picks:
            picks.append(word)
    return picks


def pick_practice_words(learning_words_in_tier_order: list[WordState], num_words: int = 3,
                        seed: int | str = 0) -> list[str]:
    """Pick the words to practise this week, most in-need first.

    Words already being worked on (tried at least once, not yet mastered -
    this is where a struggling word keeps reappearing) come before words
    that haven't been introduced yet. New words come from near the front of
    the tier's list (the next NEW_WORD_WINDOW of them), but in a random
    order and skipping look-alikes, so a week never gets a run of
    neighbouring, similar words ("the, they, then"). `seed` keeps the pick
    the same each time for the same child and the same progress.
    """
    in_progress = [w.word for w in learning_words_in_tier_order if w.times_seen > 0][:num_words]
    fresh = [w.word for w in learning_words_in_tier_order if w.times_seen == 0][:NEW_WORD_WINDOW]
    random.Random(f"{seed}|{','.join(fresh)}").shuffle(fresh)
    return in_progress + spread_out(fresh, num_words - len(in_progress), chosen=in_progress)


def shuffle_practice_words(learning_words: list[str], rng: random.Random, num_words: int = 3) -> list[str]:
    """A fresh random set of practice words from every word the child doesn't know yet,
    avoiding look-alikes (the "Shuffle unknown words" button)."""
    pool = list(learning_words)
    rng.shuffle(pool)
    return spread_out(pool, num_words)


def pick_known_words(known_words: list[str], rng: random.Random, num_words: int = 2) -> list[str]:
    """Pick `num_words` already-known words at random, to mix in with the
    practice words - if there aren't enough known words yet, just use
    whatever's available."""
    if len(known_words) <= num_words:
        return list(known_words)
    return rng.sample(known_words, num_words)
