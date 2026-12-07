import random
import unittest

from precision_worksheets.tracking import (
    MASTERY_STREAK,
    STATUS_KNOWN,
    STATUS_LEARNING,
    WordState,
    apply_result,
    pick_known_words,
    pick_practice_words,
)


class TestApplyResult(unittest.TestCase):
    def test_three_correct_in_a_row_marks_known(self):
        state = WordState("cat", STATUS_LEARNING, 0, 0, 0)
        for _ in range(MASTERY_STREAK):
            state = apply_result(state, True)
        self.assertEqual(state.status, STATUS_KNOWN)
        self.assertEqual(state.correct_streak, MASTERY_STREAK)

    def test_two_correct_then_wrong_stays_learning(self):
        state = WordState("cat", STATUS_LEARNING, 0, 0, 0)
        state = apply_result(state, True)
        state = apply_result(state, True)
        state = apply_result(state, False)
        self.assertEqual(state.status, STATUS_LEARNING)
        self.assertEqual(state.correct_streak, 0)

    def test_known_word_gotten_wrong_drops_back_to_learning(self):
        state = WordState("cat", STATUS_KNOWN, MASTERY_STREAK, 10, 9)
        state = apply_result(state, False)
        self.assertEqual(state.status, STATUS_LEARNING)
        self.assertEqual(state.correct_streak, 0)

    def test_times_seen_and_correct_accumulate(self):
        state = WordState("cat", STATUS_LEARNING, 0, 2, 1)
        state = apply_result(state, True)
        self.assertEqual(state.times_seen, 3)
        self.assertEqual(state.times_correct, 2)
        state = apply_result(state, False)
        self.assertEqual(state.times_seen, 4)
        self.assertEqual(state.times_correct, 2)


class TestPickPracticeWords(unittest.TestCase):
    def test_in_progress_words_come_before_fresh_ones(self):
        words = [
            WordState("a", STATUS_LEARNING, 0, 0, 0),  # fresh
            WordState("b", STATUS_LEARNING, 1, 2, 1),  # in progress (struggling)
            WordState("c", STATUS_LEARNING, 0, 0, 0),  # fresh
        ]
        picks = pick_practice_words(words, num_words=2)
        self.assertEqual(picks[0], "b")
        self.assertEqual(len(picks), 2)

    def test_fresh_words_come_from_near_the_front_in_a_steady_random_order(self):
        from precision_worksheets.data.word_lists import FIRST_100
        from precision_worksheets.tracking import NEW_WORD_WINDOW

        words = [WordState(w, STATUS_LEARNING, 0, 0, 0) for w in FIRST_100]
        picks = pick_practice_words(words, num_words=3, seed=1)
        self.assertEqual(len(set(picks)), 3)
        self.assertTrue(set(picks) <= set(FIRST_100[:NEW_WORD_WINDOW]))
        self.assertEqual(pick_practice_words(words, num_words=3, seed=1), picks)  # same child, same progress
        different = {tuple(pick_practice_words(words, num_words=3, seed=s)) for s in range(10)}
        self.assertGreater(len(different), 3)
        self.assertGreater(len({tuple(sorted(p)) for p in different} - {tuple(sorted(FIRST_100[:3]))}), 0)

    def test_look_alikes_are_kept_apart(self):
        similar = ["the", "they", "then", "them", "there", "said", "sad", "big"]
        words = [WordState(w, STATUS_LEARNING, 0, 0, 0) for w in similar]
        for seed in range(20):
            picks = pick_practice_words(words, num_words=3, seed=seed)
            self.assertEqual(sum(w.startswith("th") for w in picks), 1, picks)
            self.assertFalse({"said", "sad"} <= set(picks), picks)

    def test_look_alikes_still_fill_the_set_when_nothing_else_is_left(self):
        words = [WordState(w, STATUS_LEARNING, 0, 0, 0) for w in ["the", "they", "then"]]
        self.assertEqual(sorted(pick_practice_words(words, num_words=3)), ["the", "then", "they"])

    def test_shuffle_unknown_words_picks_any_unknown_word(self):
        import random

        from precision_worksheets.data.word_lists import FIRST_100
        from precision_worksheets.tracking import look_alike, shuffle_practice_words

        seen = set()
        for seed in range(30):
            picks = shuffle_practice_words(list(FIRST_100), random.Random(seed), 4)
            self.assertEqual(len(set(picks)), 4)
            self.assertFalse(any(look_alike(a, b) for a in picks for b in picks if a != b), picks)
            seen.update(picks)
        self.assertTrue(seen - set(FIRST_100[:15]))

    def test_returns_fewer_than_requested_if_pool_is_small(self):
        words = [WordState("the", STATUS_LEARNING, 0, 0, 0)]
        picks = pick_practice_words(words, num_words=3)
        self.assertEqual(picks, ["the"])

    def test_empty_pool_returns_empty_list(self):
        self.assertEqual(pick_practice_words([], num_words=3), [])


class TestPickKnownWords(unittest.TestCase):
    def test_picks_requested_count_from_a_larger_pool(self):
        rng = random.Random(1)
        picks = pick_known_words(["a", "b", "c", "d", "e"], rng, num_words=2)
        self.assertEqual(len(picks), 2)
        self.assertEqual(len(set(picks)), 2)
        for w in picks:
            self.assertIn(w, ["a", "b", "c", "d", "e"])

    def test_returns_everything_if_pool_is_smaller_than_requested(self):
        rng = random.Random(1)
        picks = pick_known_words(["a"], rng, num_words=2)
        self.assertEqual(picks, ["a"])

    def test_empty_pool_returns_empty_list(self):
        rng = random.Random(1)
        self.assertEqual(pick_known_words([], rng, num_words=2), [])


if __name__ == "__main__":
    unittest.main()
