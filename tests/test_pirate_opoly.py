import os
import math
import random
import unittest

from precision_worksheets.arcade.pirate_opoly import (
    CHARACTERS,
    BAY,
    BRIG,
    DICE,
    KRAKEN,
    N_ALL,
    N_SQUARES,
    POT_AFTER,
    POT_START,
    PRICES,
    RENT,
    SALARY,
    SET_SAIL,
    START_GOLD,
    UPGRADE,
    OpolyCard,
    OpolyGame,
    build_board,
    face_for,
    next_squares,
    prev_square,
)

try:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    HAVE_QT = True
except Exception:  # pragma: no cover - PySide6 missing / no display libs
    HAVE_QT = False

WORDS = ["the", "said", "because", "jump", "house"]


class TestBoard(unittest.TestCase):
    def test_layout(self):
        squares = build_board(WORDS, random.Random(1))
        self.assertEqual(len(squares), N_ALL)
        self.assertEqual([s.index for s in squares], list(range(N_ALL)))
        kinds = [s.kind for s in squares]
        self.assertEqual([kinds[i] for i in (SET_SAIL, BRIG, BAY, KRAKEN)], ["start", "brig", "bay", "kraken"])
        ring = kinds[:N_SQUARES]
        for kind in ("map", "game", "chest"):
            self.assertEqual(ring.count(kind), 4)
        self.assertEqual(ring.count("word"), 16)
        self.assertEqual(kinds[N_SQUARES:].count("star"), 4)
        self.assertEqual(kinds.count("fountain"), 1)

    def test_shortcuts(self):
        self.assertEqual(next_squares(4), [5, 32])
        self.assertEqual(next_squares(12), [13, 37])
        self.assertEqual(next_squares(34), [35, 39])
        self.assertEqual(next_squares(31), [0])

        def walk(start, choices):
            pos, path = start, []
            choices = list(choices)
            while True:
                options = next_squares(pos)
                pos = options[choices.pop(0)] if len(options) > 1 else options[0]
                path.append(pos)
                if pos < N_SQUARES and pos != start:
                    return path

        self.assertEqual(walk(4, [1, 0]), [32, 33, 34, 35, 36, 20])
        self.assertEqual(walk(4, [1, 1]), [32, 33, 34, 39, 40, 28])
        self.assertEqual(walk(12, [1, 0]), [37, 38, 34, 35, 36, 20])
        for sq in range(N_SQUARES, N_ALL):  # every shortcut square can be walked back out of
            self.assertIn(sq, next_squares(prev_square(sq)))

    def test_colour_pairs_show_different_words(self):
        squares = build_board(WORDS, random.Random(2))
        groups: dict[int, list[str]] = {}
        for s in squares:
            if s.kind == "word":
                groups.setdefault(s.group, []).append(s.word)
        self.assertEqual(len(groups), 8)
        for words in groups.values():
            self.assertEqual(len(words), 2)
            self.assertNotEqual(*words)


class TestDice(unittest.TestCase):
    def test_special_dice_only_roll_their_numbers(self):
        g = OpolyGame(WORDS, 1, rng=random.Random(3))
        p = g.player
        p.dice = {"golden": 30, "snail": 30, "double": 5, "steer": 2}
        self.assertTrue(all(4 <= g.roll("golden")[0] <= 6 for _ in range(30)))
        self.assertTrue(all(1 <= g.roll("snail")[0] <= 3 for _ in range(30)))
        self.assertEqual(len(g.roll("double")), 2)
        self.assertEqual(g.roll("steer", 5), [5])
        self.assertEqual(p.dice, {"double": 4, "steer": 1})

    def test_a_die_you_do_not_have_rolls_as_normal(self):
        g = OpolyGame(WORDS, 1, rng=random.Random(4))
        g.player.dice = {}
        self.assertEqual(len(g.roll("double")), 1)

    def test_every_value_has_a_face(self):
        rng = random.Random(5)
        for kind, die in DICE.items():
            for v in set(die.faces):
                self.assertEqual(die.faces[face_for(kind, v, rng) - 1], v)


class TestRules(unittest.TestCase):
    def setUp(self):
        self.g = OpolyGame(WORDS, 2, ["Lola", ""], random.Random(6))

    def word_square(self, group=0, k=0):
        return [s for s in self.g.squares if s.kind == "word" and s.group == group][k]

    def test_start(self):
        self.assertEqual([p.name for p in self.g.players], ["Lola", "Player 2"])
        self.assertEqual([p.gold for p in self.g.players], [START_GOLD, START_GOLD])
        self.assertEqual(self.g.players[1].character, "parrot")

    def test_passing_set_sail_pays_salary(self):
        self.g.player.pos = N_SQUARES - 1
        self.assertEqual(self.g.step(), SALARY)
        self.assertEqual(self.g.player.gold, START_GOLD + SALARY)
        self.g.player.pos = 1
        self.g.step(-1)
        self.assertEqual(self.g.step(-1), 0)

    def test_reading_buys_and_not_yet_does_not(self):
        sq = self.word_square()
        self.g.player.pos = sq.index
        res = self.g.answer_word(False)
        self.assertFalse(res["bought"])
        self.assertIsNone(sq.owner)
        res = self.g.answer_word(True)
        self.assertTrue(res["bought"])
        self.assertEqual((sq.owner, sq.level), (0, 1))
        self.assertEqual(self.g.player.gold, START_GOLD + 1 - PRICES[0])

    def test_upgrades_up_to_a_castle(self):
        sq = self.word_square(2)
        self.g.player.pos = sq.index
        self.g.player.gold = 100
        built = [self.g.answer_word(True) for _ in range(4)]
        self.assertTrue(built[0]["bought"])
        self.assertEqual([b["built"] for b in built[1:]], [2, 3, 0])
        self.assertEqual(sq.level, 3)
        self.assertEqual(self.g.player.gold, 100 + 4 - PRICES[1] - 2 * UPGRADE[1])

    def test_not_enough_gold(self):
        sq = self.word_square(7)
        self.g.player.pos = sq.index
        self.g.player.gold = 2
        res = self.g.answer_word(True)
        self.assertTrue(res["short"])
        self.assertIsNone(sq.owner)
        self.assertEqual(self.g.player.gold, 3)

    def test_rent_reading_halves_it_and_full_sets_double_it(self):
        a, b = [s for s in self.g.squares if s.group == 0]
        a.owner, a.level = 0, 2
        self.g.end_turn()
        self.g.player.pos = a.index
        full = RENT[2]
        res = self.g.answer_word(False)
        self.assertEqual((res["rent"], res["rent_to"]), (full, 0))
        res = self.g.answer_word(True)
        self.assertEqual(res["rent"], (full + 1) // 2)
        b.owner, b.level = 0, 1
        self.assertEqual(self.g.rent(a), full * 2)

    def test_nobody_goes_below_zero_and_shields_block_rent(self):
        sq = self.word_square()
        sq.owner, sq.level = 0, 3
        self.g.end_turn()
        p = self.g.player
        p.pos, p.gold = sq.index, 1
        res = self.g.answer_word(False)
        self.assertEqual(res["rent"], 1)
        self.assertEqual(p.gold, 0)
        p.shields = 1
        res = self.g.answer_word(False)
        self.assertTrue(res["shield"])
        self.assertEqual(p.shields, 0)

    def test_kraken_brig_and_shield(self):
        p = self.g.player
        p.pos = KRAKEN
        self.assertEqual(self.g.kraken(), "brig")
        self.assertEqual((p.pos, p.in_brig), (BRIG, True))
        self.assertFalse(self.g.escape_brig(False))
        self.assertFalse(p.in_brig)
        p.shields = 1
        self.assertEqual(self.g.kraken(), "shield")

    def test_pot_cards_and_chest(self):
        p = self.g.player
        self.g.resolve_card(OpolyCard("tax", "x", 2))
        self.assertEqual(self.g.pot, POT_START + 2)
        self.assertEqual(self.g.collect_pot(), POT_START + 2)
        self.assertEqual(self.g.pot, POT_AFTER)
        res = self.g.resolve_card(OpolyCard("party", "x", 1))
        self.assertEqual(res["from"], [1])
        self.g.resolve_card(OpolyCard("die", "x", die="steer"))
        self.assertEqual(p.dice.get("steer"), 1)
        p.pos = 5
        self.g.resolve_card(OpolyCard("home", "x"))
        self.assertEqual(p.pos, SET_SAIL)
        self.assertIsNone(self.g.open_chest(False))
        self.assertIsNotNone(self.g.open_chest(True))

    def test_mini_game_reward(self):
        before = self.g.player.gold
        res = self.g.mini_reward(3)
        self.assertEqual(self.g.player.gold, before + res["gold"])
        self.assertIn(res["die"], DICE)
        self.assertIsNone(self.g.mini_reward(1)["die"])

    def test_every_word_gets_practised_before_any_repeats(self):
        words = ["a", "b", "c", "d", "e", "f", "g"]
        g = OpolyGame(words, 1, rng=random.Random(9))
        picked = []
        for _ in range(len(words)):
            w = g.pick_word()
            picked.append(w)
            g.note_word(w, True)
        self.assertEqual(sorted(picked), sorted(words))
        g.note_word("a", True)
        self.assertNotEqual(g.pick_word(), "a")
        self.assertEqual(g.words_practised(), len(words))
        self.assertEqual(g.words_by_need()[-1], "a")

    def test_cards_use_the_least_practised_word(self):
        g = OpolyGame(["cat", "dog"], 1, rng=random.Random(2))
        g.note_word("cat", True)
        self.assertEqual(g.draw_card()[1], "dog")

    def test_star_and_fountain(self):
        g = self.g
        gold = g.player.gold
        self.assertEqual(g.star(True), 2)
        self.assertEqual(g.star(False), 0)
        self.assertEqual(g.player.gold, gold + 2)
        die = g.fountain(True)
        self.assertIn(die, DICE)
        self.assertIsNone(g.fountain(False))

    def test_rounds_and_winner_by_net_worth(self):
        self.assertEqual(self.g.total_turns, 20)
        sq = self.word_square(6)
        sq.owner, sq.level = 1, 1
        # streets count for half again what they cost, plus the top builder's bonus
        self.assertEqual(self.g.net_worth(1), START_GOLD + math.ceil(self.g.price(sq) * 1.5) + 10)
        self.assertEqual(self.g.winners(), [1])

    def test_lots_of_houses_can_beat_more_gold(self):
        g = self.g
        for grp in (0, 1):
            for k in (0, 1):
                sq = self.word_square(grp, k)
                sq.owner, sq.level = 0, 3
        g.players[0].gold = 0
        g.players[1].gold = 40  # player 1 kept their gold; player 0 spent as much on castles
        spent = sum(g.price(s) + g.upgrade_cost(s) * 2 for s in g.owned(0))
        self.assertLessEqual(spent, 40)
        self.assertEqual(g.winners(), [0])
        labels = [label for label, _v in g.bonuses(0)]
        self.assertIn("Top builder", labels)
        self.assertTrue(any("full colour set" in label for label in labels))


class TestCityLayout(unittest.TestCase):
    def test_no_two_buildings_stand_inside_each_other(self):
        import re

        from precision_worksheets.arcade.opoly_city import CityBuilder, lot_xz
        from precision_worksheets.arcade.pirate_opoly import GEO

        squares = build_board(WORDS, random.Random(1))
        builder = CityBuilder(GEO, squares, "b", "s", "w", "d", [[1, 2, 3, 4, 5, 6]] * 5)
        qml = builder.build()
        self.assertNotIn("InstanceListEntry { position: root.", qml)  # crowds come from Python now
        boxes = [(x, z, w, d) for x, z, w, d, _h in builder.buildings]
        boxes += [(*lot_xz(GEO, sq.index), 5.6, 5.6) for sq in squares if sq.kind == "word"]
        self.assertGreater(len(boxes), 60)
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                overlap = abs(a[0] - b[0]) < (a[2] + b[2]) / 2 - 0.01 and abs(a[1] - b[1]) < (a[3] + b[3]) / 2 - 0.01
                self.assertFalse(overlap, (a, b))


@unittest.skipUnless(HAVE_QT, "PySide6 not available")
class TestPirateOpolyCanvas(unittest.TestCase):
    def setUp(self):
        from precision_worksheets.arcade import sound
        from precision_worksheets.arcade.pirate_opoly import PirateOpoly

        sound.set_enabled(False)
        PirateOpoly.use_3d = False  # no graphics card in the test run
        self.addCleanup(setattr, PirateOpoly, "use_3d", True)
        self.finished = []

    def make(self):
        from precision_worksheets.arcade.pirate_opoly import PirateOpoly

        g = PirateOpoly(WORDS, on_finish=lambda score, lines, stars: self.finished.append((score, lines, stars)))
        g.resize(1000, 680)
        g._timer.stop()
        self.addCleanup(g.deleteLater)
        g.rng.seed(7)
        for _ in range(60):
            g.advance(0.05)
        self.assertEqual(g.phase, "setup")
        return g

    def start(self, g, n):
        """Pick how many are playing, then each picks a pirate on the character screen."""
        g.key(getattr(Qt, f"Key_{n}"))
        self.assertEqual(g.phase, "pick")
        for i in range(n):
            g.key(getattr(Qt, f"Key_{n - i}"))  # pick them in reverse, so nobody gets the default
        self.assertEqual([p.character for p in g.game.players], [CHARACTERS[n - 1 - i] for i in range(n)])

    def test_a_click_skips_the_countdown(self):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QMouseEvent

        g = self._fresh()
        g.advance(0.5)
        self.assertEqual(g.state, "intro")
        ev = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(10, 10), QPointF(10, 10), Qt.LeftButton, Qt.LeftButton,
                         Qt.NoModifier)
        g.mousePressEvent(ev)
        g.advance(0.05)
        self.assertEqual(g.state, "play")
        self.assertEqual(g.phase, "setup")

    def _fresh(self):
        from precision_worksheets.arcade.pirate_opoly import PirateOpoly

        g = PirateOpoly(WORDS, on_finish=lambda *a: None)
        g.resize(1000, 680)
        g._timer.stop()
        self.addCleanup(g.deleteLater)
        return g

    def test_character_select(self):
        g = self.make()
        g.key(Qt.Key_2)
        self.assertEqual(g.phase, "pick")
        self.assertFalse(g.grab().isNull())
        g.key(Qt.Key_3)            # Player 1 takes Crabby
        g.key(Qt.Key_3)            # already taken: nothing happens
        self.assertEqual(g.phase, "pick")
        self.assertIsNone(g.game)
        r = g._pick_rects()[0]
        g.click(r.center().x(), r.center().y())  # Player 2 clicks the Captain
        self.assertIsNotNone(g.game)
        self.assertEqual([p.character for p in g.game.players], ["crab", "captain"])

    def play_out(self, g, answer):
        seen = set()
        for _ in range(60000):
            if g.state == "done":
                return seen
            seen.add(g.phase)
            if g.phase == "await_roll":
                kinds = [k for k, _r in g._tray_rects()]
                g._pick_die(kinds[-1])
                g.key(Qt.Key_Space)
            elif g.phase == "steer":
                g.key(Qt.Key_3)
            elif g.phase == "choose":
                g.key(Qt.Key_2 if len(seen) % 2 else Qt.Key_1)
            elif g.phase in ("word", "chest", "brig"):
                g.key(answer)
            elif g.phase == "map":
                g.key(answer if g.card[0].kind == "challenge" else Qt.Key_Space)
            elif g.phase in ("prize", "game_intro"):
                g.key(Qt.Key_Space)
            elif g.phase == "minigame":
                g.mini._timer.stop()
                g.mini.finish(9, ["Well done"])
                g.mini.overlay_buttons[0].on_click()
            g.advance(0.05)
        self.fail("the game never finished")

    def test_two_players_play_to_the_end(self):
        g = self.make()
        g.player_name = "Lola"
        self.start(g, 2)
        seen = self.play_out(g, Qt.Key_Right)
        score, lines, _stars = self.finished[0]
        self.assertEqual(score, g.game.net_worth(0))
        self.assertEqual(g.game.turns_taken, g.game.total_turns)
        self.assertTrue(any(s.owner is not None for s in g.game.squares))
        self.assertTrue(any("practised" in line for line in lines))
        self.assertIn("choose", seen)
        self.assertIn("flyover", seen)

    def test_not_yet_every_time_buys_nothing(self):
        g = self.make()
        self.start(g, 1)
        self.play_out(g, Qt.Key_Left)
        self.assertFalse(any(s.owner is not None for s in g.game.squares))
        self.assertEqual(g.game.players[0].words_read, 0)

    def test_mini_game_pays_out_and_returns_to_the_board(self):
        g = self.make()
        self.start(g, 1)
        g.game.player.pos = 3  # the square before the first mini-game
        g._pick_die("normal")
        g.game.roll = lambda kind="normal", steer=None: [1]
        g.key(Qt.Key_Space)
        for _ in range(400):
            if g.phase == "game_intro":
                break
            g.advance(0.05)
        self.assertEqual(g.phase, "game_intro")
        gold = g.game.player.gold
        g.key(Qt.Key_Space)
        self.assertEqual(g.phase, "minigame")
        g.mini._timer.stop()
        g.mini.finish(100, ["Brilliant"])
        g.mini.overlay_buttons[0].on_click()
        self.assertIsNone(g.mini)
        self.assertEqual(g.phase, "prize")
        self.assertGreater(g.game.player.gold, gold)

    def test_taking_the_shortcut_to_the_fountain(self):
        g = self.make()
        self.start(g, 1)
        g.game.player.pos = 4
        g.game.roll = lambda kind="normal", steer=None: [3]
        g.key(Qt.Key_Space)
        for _ in range(400):
            if g.phase == "choose":
                break
            g.advance(0.05)
        self.assertEqual(g.phase, "choose")
        self.assertEqual(g.path_options, [5, 32])
        g.key(Qt.Key_2)
        for _ in range(400):
            if g.phase == "chest":
                break
            g.advance(0.05)
        self.assertEqual(g.game.player.pos, 34)
        self.assertEqual(g.read_kind, "fountain")
        g.key(Qt.Key_Right)
        self.assertEqual(g.phase, "prize")
        self.assertEqual(sum(g.game.word_seen.values()), 1)

    def test_map_and_night_buttons(self):
        g = self.make()
        self.start(g, 1)
        for _ in range(200):
            if g.phase == "await_roll":
                break
            g.advance(0.05)
        g.key(Qt.Key_M)
        self.assertTrue(g.map_view)
        self.assertFalse(g.grab().isNull())
        g.key(Qt.Key_Space)  # rolling closes the map
        g.advance(0.05)
        self.assertFalse(g.map_view)
        g.key(Qt.Key_L)
        self.assertTrue(g.night)

    def test_quick_games_never_run_over_45_seconds(self):
        from precision_worksheets.arcade.pirate_opoly import QUICK_INTRO, make_quick_game, quick_game_keys

        for key in quick_game_keys():
            done = []
            mini = make_quick_game(key, WORDS + ["caterpillar"], random.Random(1), lambda *a: done.append(a))
            mini._timer.stop()
            t = 0.0
            while not done and t < 120:
                mini.advance(0.05)  # nobody touches it: the time limit has to end it
                t += 0.05
            self.assertTrue(done, key)
            self.assertLessEqual(t, 45.0 - 2.0, key)
            self.assertLessEqual(mini.quick_seconds + QUICK_INTRO, 40.0, key)
            mini.deleteLater()

    def test_every_quick_game_starts(self):
        from precision_worksheets.arcade.pirate_opoly import make_quick_game, quick_game_keys

        for key in quick_game_keys():
            mini = make_quick_game(key, WORDS + ["caterpillar"], random.Random(1), lambda *a: None)
            mini._timer.stop()
            for _ in range(80):
                mini.advance(0.05)
            self.assertFalse(mini.grab().isNull())
            mini.deleteLater()

    def test_screens_paint(self):
        g = self.make()
        self.assertFalse(g.grab().isNull())
        self.start(g, 4)
        for _ in range(400):
            if g.phase == "await_roll":
                self.assertFalse(g.grab().isNull())
                g.key(Qt.Key_Space)
            if g.phase in ("word", "map", "chest", "game_intro"):
                self.assertFalse(g.grab().isNull())
                break
            g.advance(0.05)


if __name__ == "__main__":
    unittest.main()
