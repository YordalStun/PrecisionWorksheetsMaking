"""Pirate-opoly: the big, full Monopoly-style version of Pirate Island.

Read a word to BUY its square, then build a house -> hotel -> castle on it. Land on another pirate's
square and you pay them rent - but reading the word halves it. Collect magic dice (golden, double,
steering, snail), open treasure chests, dodge the Kraken, escape the brig and play quick arcade
mini-games - every one of them built from the child's own words. The camera swoops in to follow each
pawn round a busy island, and the richest pirate wins.

The rules live in `OpolyGame` (no Qt needed); `PirateOpoly` animates them, reusing Pirate Island's
little 3D engine on a bigger 9 x 9 board.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPicture
from PySide6.QtWidgets import QWidget

from . import sound
from .engine import (
    GOLD,
    INK,
    W,
    WHITE,
    CanvasButton,
    GameCanvas,
    circle,
    ease_in_out,
    ease_out_back,
    ellipse,
    lerp,
    qc,
    rounded,
    star,
    text,
)
from .opoly_city import (BOARD_HALF as BOARD_HALF_M, PLAZA_HALF as PLAZA_HALF_M, SHORTCUT_XZ, FOUNTAIN_POS, BOARD_TOP, DIE_HALF_M, HAVE_QUICK, PLOT_DEPTH, POT_POS, TILE_DEPTH, M, CityView, outward, path_dir,
                         square_xz)
from .pirate_island import (
    DIE_TOP,
    GROUP_COLORS,
    MAX_LEVEL,
    PIPS,
    PLAYER_COLORS,
    SCREEN_CENTRE,
    Geo,
    PirateIsland,
    Square,
    _coin,
    _deal_words,
    _normalize,
    axis_angle,
    mat_mul,
    poly,
    rot_y,
)

# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

SIDE = 9
GEO = Geo(SIDE)
N_SQUARES = GEO.n  # 32
SET_SAIL, BRIG, BAY, KRAKEN = 0, 8, 16, 24
CORNER_KINDS = {SET_SAIL: "start", BRIG: "brig", BAY: "bay", KRAKEN: "kraken"}
# What sits at positions 1..7 along every side (0 is the corner).
SIDE_KINDS = {1: "word", 2: "word", 3: "map", 4: "game", 5: "word", 6: "word", 7: "chest"}

START_GOLD = 20
SALARY = 4
READ_BONUS = 1
POT_START = 5
POT_AFTER = 3
PRICES = (4, 6, 8, 10)  # by side of the board
UPGRADE = (2, 3, 4, 5)
RENT = {1: 2, 2: 4, 3: 7}
LEVEL_NAMES = {1: "house", 2: "hotel", 3: "castle"}
ROUNDS_FOR_PLAYERS = {1: 16, 2: 10, 3: 8, 4: 6}
CHARACTERS = ("captain", "parrot", "crab", "monkey")
CHARACTER_NAMES = {"captain": "Captain", "parrot": "Polly Parrot", "crab": "Crabby", "monkey": "Cheeky Monkey"}
MINI_REWARD = {0: 1, 1: 2, 2: 4, 3: 6}
STAR_GOLD = 2
# Building pays off at the end: streets (and what's built on them) count for half again what they
# cost, the biggest builder gets a bonus, and so does every full colour set.
PROPERTY_GROWTH = 1.5
BUILDER_BONUS = 10
SET_BONUS = 5

# Shortcuts through the middle of the city, Mario Party style. From the mini-game squares on the
# south (4) and west (12) sides a pawn can turn off into town; they meet at the fountain in the town
# square (34), where you choose again: north (out at 20) or east (out at 28).
SHORTCUT_KINDS = {32: "star", 33: "chest", 34: "fountain", 35: "star", 36: "map",
                  37: "star", 38: "chest", 39: "star", 40: "map"}
N_ALL = N_SQUARES + len(SHORTCUT_KINDS)  # 41 squares in all
NEXT = {4: [5, 32], 12: [13, 37], 32: [33], 33: [34], 34: [35, 39], 35: [36], 36: [20],
        37: [38], 38: [34], 39: [40], 40: [28]}
PREV = {32: 4, 33: 32, 34: 33, 35: 34, 36: 35, 37: 12, 38: 37, 39: 34, 40: 39}
PATH_NAMES = {5: "Keep going round", 13: "Keep going round", 32: "Shortcut through town",
              37: "Shortcut through town", 35: "Up to the harbour", 39: "Out to the east side"}


def next_squares(pos: int) -> list[int]:
    return NEXT.get(pos, [(pos + 1) % N_SQUARES])


def prev_square(pos: int) -> int:
    return PREV.get(pos, (pos - 1) % N_SQUARES)


@dataclass(frozen=True)
class DieKind:
    key: str
    name: str
    blurb: str
    color: str
    faces: tuple  # the number shown on physical faces 1..6


DICE = {
    "normal": DieKind("normal", "Normal", "1 to 6", "#fffdf6", (1, 2, 3, 4, 5, 6)),
    "golden": DieKind("golden", "Golden", "4, 5 or 6!", "#ffd43b", (4, 5, 6, 4, 5, 6)),
    "double": DieKind("double", "Double", "roll two!", "#8fd3ff", (1, 2, 3, 4, 5, 6)),
    "steer": DieKind("steer", "Steering", "you pick 1-6", "#7bd88f", (1, 2, 3, 4, 5, 6)),
    "snail": DieKind("snail", "Snail", "1, 2 or 3", "#ff9ecf", (1, 2, 3, 1, 2, 3)),
}
SPECIAL_DICE = ("golden", "double", "steer", "snail")
CHEST_PRIZES = ("golden", "golden", "double", "double", "steer", "snail", "shield", "shield", "gold")


def face_for(kind: str, value: int, rng: random.Random) -> int:
    """A physical face (1..6) of this kind of die that shows `value`."""
    faces = [f for f in range(1, 7) if DICE[kind].faces[f - 1] == value]
    return rng.choice(faces) if faces else max(1, min(6, value))


@dataclass
class Pirate:
    name: str
    color: str
    character: str
    pos: int = SET_SAIL
    gold: int = START_GOLD
    words_read: int = 0
    dice: dict = field(default_factory=dict)
    shields: int = 0
    in_brig: bool = False


@dataclass(frozen=True)
class OpolyCard:
    kind: str  # challenge | gold | again | home | die | shield | tax | party | storm
    text: str
    gold: int = 0
    die: str = ""


OPOLY_CARDS = (
    OpolyCard("challenge", "Spell this word out loud!", 3),
    OpolyCard("challenge", "Read it 3 times super fast!", 3),
    OpolyCard("challenge", "Say a sentence with this word!", 3),
    OpolyCard("gold", "You dug up buried gold!", 4),
    OpolyCard("gold", "A parrot brings you shiny coins!", 2),
    OpolyCard("again", "A fair wind! Roll again."),
    OpolyCard("home", f"Sail home to SET SAIL for {SALARY} gold!"),
    OpolyCard("die", "A mermaid gives you a Golden die!", die="golden"),
    OpolyCard("die", "You fish up a Steering die!", die="steer"),
    OpolyCard("shield", "A magic shell! It shields you from rent or the Kraken once."),
    OpolyCard("tax", "Ship repairs! Pay 2 gold into Treasure Bay.", 2),
    OpolyCard("party", "Pirate party! Every pirate gives you 1 gold.", 1),
    OpolyCard("storm", "A storm! You're blown back 3 squares."),
)


def side_of(i: int) -> int:
    return i // (SIDE - 1)


def build_board(words: list[str], rng: random.Random) -> list[Square]:
    words = [w for w in words if w.strip()] or ["?"]
    slots = [i for i in range(N_SQUARES) if SIDE_KINDS.get(i % (SIDE - 1)) == "word"]
    dealt = iter(_deal_words(words, len(slots), rng))
    squares = []
    for i in range(N_SQUARES):
        side, pos = divmod(i, SIDE - 1)
        if pos == 0:
            squares.append(Square(i, CORNER_KINDS[i]))
        elif SIDE_KINDS[pos] == "word":
            squares.append(Square(i, "word", next(dealt), side * 2 + (0 if pos < 4 else 1)))
        else:
            squares.append(Square(i, SIDE_KINDS[pos]))
    for i, kind in SHORTCUT_KINDS.items():
        squares.append(Square(i, kind))
    return squares


class OpolyGame:
    """The rules only - the canvas calls these one step at a time so it can animate each."""

    def __init__(self, words: list[str], n_players: int, names: list[str] | None = None,
                 rng: random.Random | None = None, squares: list[Square] | None = None,
                 characters: list[str] | None = None):
        self.rng = rng or random.Random()
        self.words = [w for w in words if w.strip()] or ["?"]
        self.squares = squares if squares is not None else build_board(self.words, self.rng)
        characters = list(characters or [])
        n = max(1, min(4, n_players))
        names = list(names or [])
        self.players = [
            Pirate(names[i] if i < len(names) and names[i] else f"Player {i + 1}", PLAYER_COLORS[i],
                   characters[i] if i < len(characters) and characters[i] in CHARACTERS else CHARACTERS[i],
                   dice={"golden": 1})
            for i in range(n)
        ]
        self.rounds = ROUNDS_FOR_PLAYERS[n]
        self.total_turns = self.rounds * n
        self.turns_taken = 0
        self.current = 0
        self.pot = POT_START
        self._deck: list[OpolyCard] = []
        # every word's tally this game, so the cards, chests and stars can pick the least practised
        self.word_seen = {w: 0 for w in self.words}
        self.word_right = {w: 0 for w in self.words}

    # -- state ------------------------------------------------------------------
    @property
    def player(self) -> Pirate:
        return self.players[self.current]

    @property
    def round_number(self) -> int:
        return min(self.rounds, self.turns_taken // len(self.players) + 1)

    @property
    def done(self) -> bool:
        return self.turns_taken >= self.total_turns

    def square_here(self) -> Square:
        return self.squares[self.player.pos]

    def price(self, sq: Square) -> int:
        return PRICES[side_of(sq.index)]

    def upgrade_cost(self, sq: Square) -> int:
        return UPGRADE[side_of(sq.index)]

    def has_set(self, owner: int, group: int) -> bool:
        return all(s.owner == owner for s in self.squares if s.group == group)

    def rent(self, sq: Square) -> int:
        if sq.owner is None:
            return 0
        base = RENT[sq.level] + side_of(sq.index)
        return base * 2 if self.has_set(sq.owner, sq.group) else base

    def owned(self, i: int) -> list[Square]:
        return [s for s in self.squares if s.owner == i]

    def property_value(self, sq: Square) -> int:
        """What a street is worth at the end: half again what was paid for it and its buildings."""
        return math.ceil((self.price(sq) + self.upgrade_cost(sq) * (sq.level - 1)) * PROPERTY_GROWTH)

    def buildings(self, i: int) -> int:
        """Houses count 1, hotels 2, castles 3."""
        return sum(s.level for s in self.owned(i))

    def full_sets(self, i: int) -> int:
        groups = {s.group for s in self.owned(i) if s.group >= 0}
        return sum(1 for grp in groups if self.has_set(i, grp))

    def bonuses(self, i: int) -> list[tuple[str, int]]:
        """End-of-game bonuses: the top builder (ties all get it) and every full colour set."""
        out = []
        built = [self.buildings(k) for k in range(len(self.players))]
        if built[i] > 0 and built[i] == max(built):
            out.append(("Top builder", BUILDER_BONUS))
        sets = self.full_sets(i)
        if sets:
            out.append((f"{sets} full colour set{'s' if sets > 1 else ''}", SET_BONUS * sets))
        return out

    def net_worth(self, i: int) -> int:
        return (self.players[i].gold + sum(self.property_value(s) for s in self.owned(i))
                + sum(v for _label, v in self.bonuses(i)))

    def winners(self) -> list[int]:
        worth = [self.net_worth(i) for i in range(len(self.players))]
        best = max(worth)
        return [i for i, w in enumerate(worth) if w == best]

    # -- moves ------------------------------------------------------------------
    def roll(self, kind: str = "normal", steer: int | None = None) -> list[int]:
        """Roll a die of `kind` (used up if it's a special one). Returns one value, or two for double dice."""
        p = self.player
        if kind != "normal":
            if p.dice.get(kind, 0) <= 0:
                kind = "normal"
            else:
                p.dice[kind] -= 1
                if not p.dice[kind]:
                    del p.dice[kind]
        if kind == "double":
            return [self.rng.randint(1, 6), self.rng.randint(1, 6)]
        if kind == "steer":
            return [max(1, min(6, steer or self.rng.randint(1, 6)))]
        return [self.rng.choice(DICE[kind].faces)]

    def next_squares(self, pos: int | None = None) -> list[int]:
        return next_squares(self.player.pos if pos is None else pos)

    def prev_square(self, pos: int | None = None) -> int:
        return prev_square(self.player.pos if pos is None else pos)

    def step_to(self, to: int, forward: bool = True) -> int:
        """Move to a neighbouring square; sailing forward onto/past SET SAIL earns the salary (returned)."""
        p = self.player
        p.pos = to
        if forward and to == SET_SAIL:
            p.gold += SALARY
            return SALARY
        return 0

    def step(self, direction: int = 1) -> int:
        """One square forward (the first way, at a fork) or back."""
        if direction > 0:
            return self.step_to(self.next_squares()[0])
        return self.step_to(self.prev_square(), forward=False)

    # -- practising every word ---------------------------------------------------
    def words_by_need(self) -> list[str]:
        """The child's words, least practised this game first (ties in a random order)."""
        order = list(self.words)
        self.rng.shuffle(order)
        return sorted(order, key=lambda w: (self.word_seen.get(w, 0), self.word_right.get(w, 0)))

    def pick_word(self) -> str:
        return self.words_by_need()[0]

    def note_word(self, word: str, ok: bool) -> None:
        self.word_seen[word] = self.word_seen.get(word, 0) + 1
        if ok:
            self.word_right[word] = self.word_right.get(word, 0) + 1

    def words_practised(self) -> int:
        return sum(1 for w in self.words if self.word_seen.get(w))

    def star(self, ok: bool) -> int:
        if not ok:
            return 0
        self.player.gold += STAR_GOLD
        self.player.words_read += 1
        return STAR_GOLD

    def fountain(self, ok: bool) -> str | None:
        """Read the word at the fountain for a magic die."""
        if not ok:
            return None
        self.player.words_read += 1
        die = self.rng.choice(SPECIAL_DICE)
        self.give(die)
        return die

    def pay(self, frm: int, to: int | None, amount: int) -> int:
        """Pay up to `amount` (nobody goes below 0 - there's no going bust here). `to=None` = the pot."""
        paid = max(0, min(amount, self.players[frm].gold))
        self.players[frm].gold -= paid
        if to is None:
            self.pot += paid
        else:
            self.players[to].gold += paid
        return paid

    def answer_word(self, ok: bool) -> dict:
        sq = self.square_here()
        p = self.player
        out = {"bonus": 0, "bought": False, "built": 0, "cost": 0, "short": False, "rent": 0, "rent_to": None,
               "shield": False, "full_set": False}
        if ok:
            p.gold += READ_BONUS
            p.words_read += 1
            out["bonus"] = READ_BONUS
        if sq.owner is None:
            if ok:
                cost = self.price(sq)
                if p.gold >= cost:
                    p.gold -= cost
                    sq.owner, sq.level = self.current, 1
                    out.update(bought=True, cost=cost, full_set=self.has_set(self.current, sq.group))
                else:
                    out["short"] = True
        elif sq.owner == self.current:
            if ok and sq.level < MAX_LEVEL:
                cost = self.upgrade_cost(sq)
                if p.gold >= cost:
                    p.gold -= cost
                    sq.level += 1
                    out.update(built=sq.level, cost=cost)
                else:
                    out["short"] = True
        else:
            rent = self.rent(sq)
            if ok:
                rent = (rent + 1) // 2
            out["rent_to"] = sq.owner
            if p.shields > 0:
                p.shields -= 1
                out["shield"] = True
            else:
                out["rent"] = self.pay(self.current, sq.owner, rent)
        return out

    def draw_card(self) -> tuple[OpolyCard, str]:
        if not self._deck:
            self._deck = list(OPOLY_CARDS)
            self.rng.shuffle(self._deck)
        return self._deck.pop(), self.pick_word()

    def resolve_card(self, card: OpolyCard, ok: bool = True) -> dict:
        """Everything except the storm's slide back (which the canvas animates square by square)."""
        p = self.player
        out = {"gold": 0, "paid": 0, "from": []}
        if card.kind == "challenge" and ok or card.kind == "gold":
            p.gold += card.gold
            out["gold"] = card.gold
        elif card.kind == "home":
            p.pos = SET_SAIL
            p.gold += SALARY
            out["gold"] = SALARY
        elif card.kind == "die":
            p.dice[card.die] = p.dice.get(card.die, 0) + 1
        elif card.kind == "shield":
            p.shields += 1
        elif card.kind == "tax":
            out["paid"] = self.pay(self.current, None, card.gold)
        elif card.kind == "party":
            for i in range(len(self.players)):
                if i != self.current and self.pay(i, self.current, card.gold):
                    out["from"].append(i)
            out["gold"] = len(out["from"]) * card.gold
        return out

    def give(self, prize: str) -> None:
        p = self.player
        if prize == "shield":
            p.shields += 1
        elif prize == "gold":
            p.gold += 3
        else:
            p.dice[prize] = p.dice.get(prize, 0) + 1

    def open_chest(self, ok: bool) -> str | None:
        if not ok:
            return None
        prize = self.rng.choice(CHEST_PRIZES)
        self.give(prize)
        return prize

    def collect_pot(self) -> int:
        amount, self.pot = self.pot, POT_AFTER
        self.player.gold += amount
        return amount

    def kraken(self) -> str:
        p = self.player
        if p.shields > 0:
            p.shields -= 1
            return "shield"
        p.pos = BRIG
        p.in_brig = True
        return "brig"

    def escape_brig(self, ok: bool) -> bool:
        # One turn in the brig at most: read the word to roll straight away, otherwise out next turn.
        self.player.in_brig = False
        return ok

    def mini_reward(self, stars: int) -> dict:
        gold = MINI_REWARD.get(max(0, min(3, stars)), 1)
        self.player.gold += gold
        die = None
        if stars >= 3:
            die = self.rng.choice(SPECIAL_DICE)
            self.give(die)
        return {"gold": gold, "die": die}

    def end_turn(self, extra: bool = False) -> None:
        if extra:
            return
        self.turns_taken += 1
        self.current = (self.current + 1) % len(self.players)


# ---------------------------------------------------------------------------
# Quick versions of the arcade games for the mini-game squares
# ---------------------------------------------------------------------------

_QUICK: dict[str, type] = {}


def quick_game_keys() -> list[str]:
    return ["flash", "pop", "whack", "catch", "memory", "peek", "scramble"]


QUICK_SECONDS = {"flash": 25, "whack": 25, "catch": 25, "pop": 35, "peek": 35, "memory": 35, "scramble": 35}
QUICK_INTRO = 2.6  # the 3-2-1 countdown before a game starts


def make_quick_game(key: str, words: list[str], rng: random.Random, on_finish, parent=None):
    """A short version of an arcade game using the child's words - never more than about 40 seconds
    (countdown included): every game gets a hard time limit, and the round-based ones are shorter too.
    `words` should come most-needed first: games that only use a few words take the first ones."""
    from . import games

    if not _QUICK:
        class QuickMixin:
            quick_seconds = 35

            def start_game(self) -> None:
                super().start_game()
                self.start_timer(self.quick_seconds)

            def tick(self, dt: float) -> None:
                super().tick(dt)
                if self.state == "play" and self.timer_total and self.timer_left <= 0:
                    self.finish(*self.times_up())

            def times_up(self) -> tuple[float, list[str]]:
                return self.score, ["Time's up!"]

            def keyPressEvent(self, event) -> None:
                if self.state == "done" and event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
                    if self.state_t > 0.6 and self.overlay_buttons:
                        self.overlay_buttons[0].on_click()
                    return
                super().keyPressEvent(event)

        def pop_up(self):
            return self.score, [f"Time's up! {self.score} popped first try"]

        def peek_up(self):
            return self.score, [f"Time's up! {self.score} remembered"]

        def memory_up(self):
            left = len(self.words) - self.pairs
            return self.moves + left * 4, [f"Time's up! {self.pairs} of {len(self.words)} pairs found"]

        def train_up(self):
            left = len(self.order) - self.i
            return self.oops + left * 3, [f"Time's up! {self.i} of {len(self.order)} words built"]

        specs = {
            "flash": (games.RocketBlitz, {"star_thresholds": (4, 7, 11)}),
            "pop": (games.BubblePop, {"ROUNDS": 4, "star_thresholds": (2, 3, 4), "times_up": pop_up}),
            "whack": (games.WhackAWord, {"star_thresholds": (3, 6, 9)}),
            "catch": (games.WordCatcher, {"star_thresholds": (3, 6, 9)}),
            "memory": (games.MemoryMatch, {"times_up": memory_up}),
            "peek": (games.PeekabooOwl, {"ROUNDS": 4, "star_thresholds": (2, 3, 4), "times_up": peek_up}),
            "scramble": (games.LetterTrain, {"times_up": train_up}),
        }
        for k, (base, attrs) in specs.items():
            _QUICK[k] = type(f"Quick{base.__name__}", (QuickMixin, base), dict(attrs, quick_seconds=QUICK_SECONDS[k]))
    words = [w for w in words if w.strip()] or ["?"]
    limit = {"memory": 3, "scramble": 2}.get(key)
    if limit:
        words = words[:limit]
    return _QUICK[key](words, on_finish=on_finish, parent=parent)


def quick_game_title(key: str) -> str:
    from .games import GAME_CLASSES

    return GAME_CLASSES[key].title


# ---------------------------------------------------------------------------
# Little 2D drawings of the four pawn characters (feet at 0,0; 1 unit ~ a pawn's height / 0.75)
# ---------------------------------------------------------------------------

def _ink(k: float, w: float = 2.0) -> QPen:
    return QPen(INK, w / k, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)


def _thick_line(p: QPainter, pts, color, width: float, k: float) -> None:
    path = QPainterPath(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(INK, width + 4.0 / k, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(qc(color), width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)


def draw_parrot(p: QPainter, k: float, color, t: float, flapping: bool) -> None:
    c = qc(color)
    lw = 2.0 / k
    flap = math.sin(t * 22) if flapping else 0.0

    def wing(front: bool) -> None:
        p.save()
        p.translate(-0.02, -0.4)
        angle = (25 if front else 10) if not flapping else (-35 + 55 * flap) * (1 if front else -1)
        p.rotate(angle)
        p.setPen(_ink(k))
        p.setBrush(c.darker(118) if front else c.darker(140))
        p.drawEllipse(QRectF(-0.06, -0.02, 0.12, 0.28 if not flapping else 0.3))
        p.restore()

    poly(p, [QPointF(-0.05, -0.2), QPointF(-0.22, 0.02), QPointF(-0.13, 0.05), QPointF(0.03, -0.12)],
         c.darker(135), INK, lw)
    p.setPen(QPen(QColor("#f59e0b"), 3.0 / k, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(-0.04, -0.1), QPointF(-0.05, 0.0))
    p.drawLine(QPointF(0.04, -0.1), QPointF(0.05, 0.0))
    if flapping:
        wing(False)
    ellipse(p, 0, -0.3, 0.14, 0.21, c, INK, lw)
    ellipse(p, 0.045, -0.25, 0.075, 0.14, QColor("#ffe066"), None)
    for j, a in enumerate((-35, -10, 15)):
        p.save()
        p.translate(0.0 + j * 0.03, -0.66)
        p.rotate(a)
        p.setPen(_ink(k, 1.5))
        p.setBrush(QColor("#ffcc33") if j == 1 else c.lighter(120))
        p.drawEllipse(QRectF(-0.025, -0.1, 0.05, 0.11))
        p.restore()
    circle(p, 0.03, -0.56, 0.12, c.lighter(112), INK, lw)
    circle(p, 0.07, -0.585, 0.042, WHITE, INK, lw * 0.7)
    circle(p, 0.082, -0.585, 0.021, INK)
    beak = QPainterPath(QPointF(0.12, -0.61))
    beak.quadTo(QPointF(0.25, -0.61), QPointF(0.2, -0.47))
    beak.quadTo(QPointF(0.16, -0.52), QPointF(0.11, -0.52))
    beak.closeSubpath()
    p.setPen(_ink(k))
    p.setBrush(QColor("#ffb703"))
    p.drawPath(beak)
    wing(True)


def draw_crab(p: QPainter, k: float, color, t: float, scuttling: bool) -> None:
    c = qc(color)
    lw = 2.0 / k
    speed = 20 if scuttling else 3
    for s in (-1, 1):
        for j in range(3):
            wig = math.sin(t * speed + j * 1.7 + (0 if s > 0 else 1)) * 0.03
            pts = [QPointF(s * 0.1, -0.13 + j * 0.035), QPointF(s * 0.22, -0.18 + j * 0.05 + wig),
                   QPointF(s * (0.27 + j * 0.015), 0.0)]
            _thick_line(p, pts, c.darker(125), 0.035, k)
    for s in (-1, 1):
        snap = 30 + 25 * max(0.0, math.sin(t * (9 if scuttling else 2.5) + s))
        _thick_line(p, [QPointF(s * 0.14, -0.2), QPointF(s * 0.25, -0.33)], c.darker(115), 0.045, k)
        mouth = 45 if s > 0 else 135
        p.setPen(_ink(k))
        p.setBrush(c.lighter(110))
        p.drawPie(QRectF(s * 0.28 - 0.085, -0.47, 0.17, 0.17), int((mouth + snap / 2) * 16), int((360 - snap) * 16))
    ellipse(p, 0, -0.17, 0.22, 0.13, c, INK, lw)
    for dx, dy, r in ((-0.09, -0.21, 0.025), (0.07, -0.23, 0.02), (0.0, -0.13, 0.018)):
        circle(p, dx, dy, r, c.lighter(135))
    for s in (-1, 1):
        sway = math.sin(t * 2.2 + s) * 0.015
        _thick_line(p, [QPointF(s * 0.06, -0.27), QPointF(s * 0.07 + sway, -0.42)], c.darker(110), 0.025, k)
        circle(p, s * 0.07 + sway, -0.44, 0.048, WHITE, INK, lw * 0.8)
        circle(p, s * 0.075 + sway, -0.44, 0.022, INK)
    smile = QPainterPath(QPointF(-0.06, -0.15))
    smile.quadTo(QPointF(0, -0.09), QPointF(0.06, -0.15))
    p.setPen(_ink(k, 2.2))
    p.setBrush(Qt.NoBrush)
    p.drawPath(smile)


def draw_monkey(p: QPainter, k: float, color, t: float, spin: float = 0.0) -> None:
    brown, tan = QColor("#8b5a2b"), QColor("#ecc9a0")
    lw = 2.0 / k
    p.save()
    if spin:
        p.translate(0, -0.33)
        p.rotate(spin)
        p.translate(0, 0.33)
    tail = QPainterPath(QPointF(-0.08, -0.14))
    tail.cubicTo(QPointF(-0.32, -0.1), QPointF(-0.34, -0.42), QPointF(-0.2, -0.44))
    tail.quadTo(QPointF(-0.12, -0.44), QPointF(-0.15, -0.36))
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(INK, 0.055 + 4.0 / k, Qt.SolidLine, Qt.RoundCap))
    p.drawPath(tail)
    p.setPen(QPen(brown, 0.055, Qt.SolidLine, Qt.RoundCap))
    p.drawPath(tail)
    for s in (-1, 1):
        ellipse(p, s * 0.07, -0.04, 0.06, 0.04, brown, INK, lw)
    ellipse(p, 0, -0.2, 0.13, 0.15, brown, INK, lw)
    ellipse(p, 0, -0.18, 0.08, 0.1, tan, None)
    wave = math.sin(t * 4) * 0.04
    for s in (-1, 1):
        hand = QPointF(s * 0.21, -0.4 + (wave if s > 0 else -wave))
        _thick_line(p, [QPointF(s * 0.1, -0.27), hand], brown, 0.05, k)
        circle(p, hand.x(), hand.y(), 0.035, tan, INK, lw * 0.8)
    for s in (-1, 1):
        circle(p, s * 0.145, -0.5, 0.055, brown, INK, lw)
        circle(p, s * 0.145, -0.5, 0.03, tan)
    circle(p, 0, -0.48, 0.14, brown, INK, lw)
    ellipse(p, 0, -0.45, 0.1, 0.085, tan, None)
    for s in (-1, 1):
        circle(p, s * 0.042, -0.5, 0.022, INK)
        circle(p, s * 0.042 + 0.008, -0.508, 0.007, WHITE)
    smile = QPainterPath(QPointF(-0.045, -0.43))
    smile.quadTo(QPointF(0, -0.39), QPointF(0.045, -0.43))
    p.setPen(_ink(k, 2))
    p.setBrush(Qt.NoBrush)
    p.drawPath(smile)
    band = QPainterPath(QPointF(-0.135, -0.53))
    band.quadTo(QPointF(0, -0.6), QPointF(0.135, -0.53))
    band.lineTo(QPointF(0.12, -0.59))
    band.quadTo(QPointF(0, -0.67), QPointF(-0.12, -0.59))
    band.closeSubpath()
    p.setPen(_ink(k, 1.6))
    p.setBrush(qc(color))
    p.drawPath(band)
    for dy in (-0.02, 0.03):
        poly(p, [QPointF(0.12, -0.565), QPointF(0.22, -0.6 + dy), QPointF(0.2, -0.53 + dy)], qc(color), INK, lw * 0.8)
    p.restore()


def draw_captain_icon(p: QPainter, k: float, color) -> None:
    c = qc(color)
    lw = 2.0 / k
    body = QPainterPath(QPointF(-0.17, 0))
    body.cubicTo(QPointF(-0.17, -0.2), QPointF(-0.08, -0.32), QPointF(-0.07, -0.38))
    body.lineTo(QPointF(0.07, -0.38))
    body.cubicTo(QPointF(0.08, -0.32), QPointF(0.17, -0.2), QPointF(0.17, 0))
    body.closeSubpath()
    p.setPen(_ink(k))
    p.setBrush(c)
    p.drawPath(body)
    circle(p, 0, -0.5, 0.14, QColor("#ffe2c6"), INK, lw)
    circle(p, -0.05, -0.5, 0.035, INK)
    circle(p, 0.05, -0.5, 0.022, INK)
    p.setPen(_ink(k, 1.5))
    p.drawLine(QPointF(-0.12, -0.56), QPointF(0.1, -0.6))
    hat = QPainterPath(QPointF(-0.21, -0.58))
    hat.quadTo(QPointF(0, -0.52), QPointF(0.21, -0.58))
    hat.quadTo(QPointF(0.12, -0.64), QPointF(0.1, -0.71))
    hat.quadTo(QPointF(0, -0.8), QPointF(-0.1, -0.71))
    hat.quadTo(QPointF(-0.12, -0.64), QPointF(-0.21, -0.58))
    p.setPen(_ink(k))
    p.setBrush(QColor("#2b2540"))
    p.drawPath(hat)
    circle(p, 0, -0.68, 0.03, WHITE)


def draw_character(p: QPainter, character: str, k: float, color, t: float, moving: bool = False,
                   spin: float = 0.0) -> None:
    """Draws a character at the painter's origin (its feet), k pixels per unit."""
    p.save()
    p.scale(k, k)
    if character == "parrot":
        draw_parrot(p, k, color, t, moving)
    elif character == "crab":
        draw_crab(p, k, color, t, moving)
    elif character == "monkey":
        draw_monkey(p, k, color, t, spin)
    else:
        draw_captain_icon(p, k, color)
    p.restore()


def draw_die_icon(p: QPainter, cx: float, cy: float, s: float, kind: str, value: int = 5) -> None:
    die = DICE[kind]
    r = QRectF(cx - s / 2, cy - s / 2, s, s)
    rounded(p, r.translated(0, s * 0.08), s * 0.22, qc(die.color).darker(140))
    rounded(p, r, s * 0.22, die.color, INK, 2.5)
    p.setPen(Qt.NoPen)
    p.setBrush(INK)
    for x, y in PIPS[value]:
        p.drawEllipse(QPointF(r.left() + x / 100 * s, r.top() + y / 100 * s), s * 0.085, s * 0.085)
    if kind == "steer":
        p.setPen(QPen(QColor("#1b6e3a"), max(1.5, s * 0.05)))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), s * 0.36, s * 0.36)


def draw_shield_icon(p: QPainter, cx: float, cy: float, s: float) -> None:
    path = QPainterPath(QPointF(cx, cy + s * 0.45))
    for j in range(5):
        a = math.pi + j * math.pi / 4
        path.lineTo(QPointF(cx + math.cos(a) * s * 0.5, cy + math.sin(a) * s * 0.5 + s * 0.1))
    path.closeSubpath()
    p.setPen(QPen(INK, 2))
    p.setBrush(QColor("#ffc6e0"))
    p.drawPath(path)
    p.setPen(QPen(QColor("#e0709f"), 2))
    for j in range(1, 5):
        a = math.pi + j * math.pi / 5
        p.drawLine(QPointF(cx, cy + s * 0.4), QPointF(cx + math.cos(a) * s * 0.42, cy + math.sin(a) * s * 0.42 + s * 0.1))


def draw_opoly_icon(p: QPainter, cx: float, cy: float, s: float, t: float) -> None:
    """The Pirate-opoly picture on its hub tile: an island with a volcano, a castle and a golden die."""
    ellipse(p, cx, cy + s * 0.14, s * 0.66, s * 0.3, QColor(255, 255, 255, 90))
    top = [QPointF(cx, cy - s * 0.16), QPointF(cx + s * 0.55, cy + s * 0.08), QPointF(cx, cy + s * 0.32),
           QPointF(cx - s * 0.55, cy + s * 0.08)]
    poly(p, [top[3], top[2], QPointF(cx, cy + s * 0.4), QPointF(cx - s * 0.55, cy + s * 0.16)], "#d29a55", INK, 2.5)
    poly(p, [top[2], top[1], QPointF(cx + s * 0.55, cy + s * 0.16), QPointF(cx, cy + s * 0.4)], "#b9814a", INK, 2.5)
    poly(p, top, "#f7dda4", INK, 3)
    for j in range(10):
        u = (j + 0.5) / 10
        a, b = (top[0], top[1]) if j < 5 else (top[3], top[2])
        uu = (u * 2) % 1
        ellipse(p, a.x() + (b.x() - a.x()) * uu, a.y() + (b.y() - a.y()) * uu + s * 0.03, s * 0.03, s * 0.018,
                GROUP_COLORS[j % 8], INK, 1.2)
    vx, vy = cx - s * 0.16, cy + s * 0.02
    poly(p, [QPointF(vx - s * 0.17, vy + s * 0.06), QPointF(vx - s * 0.05, vy - s * 0.2), QPointF(vx + s * 0.05, vy - s * 0.2),
             QPointF(vx + s * 0.17, vy + s * 0.06)], "#8d6748", INK, 2)
    ellipse(p, vx, vy - s * 0.2, s * 0.05, s * 0.018, "#ff7b29", INK, 1.2)
    for j in range(3):
        u = (t * 0.6 + j / 3) % 1
        circle(p, vx + math.sin(u * 5 + j) * s * 0.04, vy - s * 0.25 - u * s * 0.3, s * (0.03 + 0.04 * u),
               QColor(240, 240, 245, int(220 * (1 - u))))
    kx, ky = cx + s * 0.12, cy + s * 0.04
    rounded(p, QRectF(kx - s * 0.08, ky - s * 0.12, s * 0.16, s * 0.14), 2, "#f2cf86", INK, 2)
    for dx in (-0.08, 0.04):
        rounded(p, QRectF(kx + dx * s, ky - s * 0.16, s * 0.04, s * 0.05), 1, "#f7dda4", INK, 1.5)
    p.setPen(QPen(INK, 2))
    p.drawLine(QPointF(kx, ky - s * 0.12), QPointF(kx, ky - s * 0.27))
    poly(p, [QPointF(kx, ky - s * 0.27), QPointF(kx + s * 0.1, ky - s * 0.235 + math.sin(t * 6) * 2), QPointF(kx, ky - s * 0.2)],
         "#ff5d5d", INK, 1.5)
    bob = abs(math.sin(t * 3)) * s * 0.1
    draw_die_icon(p, cx + s * 0.36, cy - s * 0.12 - bob, s * 0.2, "golden", 6)


# ---------------------------------------------------------------------------
# The game: the rules above, played out in the 3D city (opoly_city.CityView) with the cards,
# panels and buttons painted on a see-through layer on top.
# ---------------------------------------------------------------------------

# seconds per square, height (m), bounces per square: the captain jogs, Polly flies, Crabby scuttles, Cheeky flips
HOPS = {"captain": (0.42, 0.35), "parrot": (0.42, 1.6), "crab": (0.38, 0.15), "monkey": (0.48, 1.8)}
BOUNCES = {"captain": 2, "parrot": 1, "crab": 3, "monkey": 1}
CARD_PHASES = ("word", "map", "chest", "brig", "prize", "game_intro")
YES_KEYS = (Qt.Key_Right, Qt.Key_Y, Qt.Key_Return, Qt.Key_Enter)
NO_KEYS = (Qt.Key_Left, Qt.Key_N)
DIE_KIND_ORDER = ("normal", "golden", "double", "steer", "snail")
SKY_TARGET = (0.0, 0.0, -6.0)
POT_XYZ = (POT_POS[0], BOARD_TOP + 3.4, POT_POS[1])
DIE_REST = BOARD_TOP + DIE_HALF_M


class _Overlay(QWidget):
    """A see-through layer over the 3D view; the game paints its 2D bits (cards, panels, buttons) here."""

    def __init__(self, canvas: GameCanvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)

    def paintEvent(self, _event) -> None:
        pic = getattr(self.canvas, "_hud_pic", None)
        if pic is None:
            self.canvas.paint_frame(self)
            return
        p = QPainter(self)
        p.drawPicture(0, 0, pic)
        p.end()


class PirateOpoly(PirateIsland):
    key_name = "opoly"
    title = "Pirate-opoly"
    instructions = ("Read a word to BUY its square - then build a house, a hotel, a castle!\n"
                    "Land on another pirate's square? Pay rent - read the word to pay half.\n"
                    "Build lots - streets with houses are worth extra at the end. The richest pirate wins!")
    star_thresholds = (25, 40, 55)
    geo = GEO
    TEX_SCALE = 2.09  # a 2048 x 2048 board picture: sharp at street level, quick to hand to the graphics card
    use_3d = True  # tests switch the 3D city off

    # -- setup ------------------------------------------------------------
    def start_game(self) -> None:
        super().start_game()
        self.squares = build_board(self.words, self.rng)
        self.game: OpolyGame | None = None
        self.dice_objs: list[dict] = []  # the dice appear when they're thrown
        self.die_choice = "normal"
        self.cam_eye = [0.0, 260.0, 180.0]
        self.cam_target = list(SKY_TARGET)
        self.flights: list[dict] = []
        self.prize: dict | None = None
        self.card = None
        self.word = ""
        self.mini = None
        self.mini_key = ""
        self.last_mini = ""
        self.fly_then = None
        self.kraken_t = -99.0
        self.erupt_t = -99.0
        self.cheer_t = -99.0
        self.flyover_round = 1
        self.map_view = False
        self.night = getattr(self, "night", False)  # kept across "Play again"
        self.path_options: list[int] = []
        self.cheer_at: dict[int, float] = {}  # player -> when they last celebrated
        self.sad_at: dict[int, float] = {}
        self._fps = 0.0
        self._last_coin_sound = 0.0
        self._lots_shown: dict[int, tuple] = {}
        if self.use_3d and HAVE_QUICK:
            # Show a "building the city" card at once; the city is built straight after it's on screen
            # (see paintEvent), so the window never just sits there frozen.
            for child in (getattr(self, "city", None), getattr(self, "overlay", None)):
                if child is not None:
                    child.hide()
            self._loading = "waiting"
            self.update()
        else:
            self._build_city()

    INTRO_SECONDS = 0.7 * 3 + 0.5  # the countdown on the title card (see GameCanvas.advance)

    def _skip_intro(self) -> bool:
        """A click or key on the title card starts straight away."""
        if self.state == "intro" and not getattr(self, "_loading", None) and self.state_t > 0.3:
            self.state_t = max(self.state_t, self.INTRO_SECONDS)
            self._last_count = 1  # so the "go!" sound still plays
            return True
        return False

    def mousePressEvent(self, event) -> None:
        if not self._skip_intro():
            super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() != Qt.Key_Escape and self._skip_intro():
            return
        super().keyPressEvent(event)

    def _draw_intro(self, p: QPainter) -> None:
        super()._draw_intro(p)
        text(p, "Click or press a key to start now", W / 2, 562, 17, WHITE, INK, 4, max_w=600)

    def _finish_loading(self) -> None:
        if getattr(self, "_loading", None) != "painted":
            return
        self._loading = "building"
        self._build_city()
        self._loading = None
        self.state_t = 0.0  # the intro starts now
        self._last = 0

    def _draw_loading(self, p: QPainter) -> None:
        g = QLinearGradient(0, 0, 0, self.height())
        g.setColorAt(0, QColor("#7cc6f5"))
        g.setColorAt(1, QColor("#e6f6ff"))
        p.fillRect(self.rect(), g)
        s, ox, oy = self._transform()
        p.translate(ox, oy)
        p.scale(s, s)
        card = QRectF(W / 2 - 300, 200, 600, 280)
        rounded(p, card, 34, WHITE, INK, 5, shadow=10)
        text(p, self.title, W / 2, 262, 40, "#ff6363", INK, 8, max_w=540)
        text(p, "Building the city...", W / 2, 322, 22, "#6b5ca5", bold=False, max_w=540)
        for i, kind in enumerate(CHARACTERS):
            p.save()
            p.translate(W / 2 + (i - 1.5) * 120, 462)
            draw_character(p, kind, 100, PLAYER_COLORS[i], i * 0.7)
            p.restore()

    def _build_city(self) -> None:
        old = getattr(self, "city", None)
        if old is not None:
            old.hide()
            old.deleteLater()
        self.city = None
        self.city_error = ""
        if self.use_3d and HAVE_QUICK:
            try:
                city = CityView(self.geo, self.squares, self._board_texture(),
                                [(k, DICE[k].color) for k in DIE_KIND_ORDER], [list(DICE[k].faces) for k in DIE_KIND_ORDER],
                                GROUP_COLORS, parent=self)
                if city.ok:
                    self.city = city
                    city.set_night(getattr(self, "night", False))
                else:
                    self.city_error = city.errors_text
                    city.deleteLater()
            except Exception as exc:  # pragma: no cover - no 3D on this computer
                self.city_error = str(exc)
        if self.city is not None:
            if getattr(self, "overlay", None) is None:
                self.overlay = _Overlay(self)
            self.city.setGeometry(self.rect())
            self.city.show()
            self.city.lower()
            self.overlay.setGeometry(self.rect())
            self.overlay.raise_()
            self.overlay.show()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        for child in (getattr(self, "city", None), getattr(self, "overlay", None), getattr(self, "mini", None)):
            if child is not None:
                child.setGeometry(self.rect())

    def paintEvent(self, event) -> None:
        loading = getattr(self, "_loading", None)
        if loading:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setRenderHint(QPainter.TextAntialiasing)
            self._draw_loading(p)
            p.end()
            if loading == "waiting":
                self._loading = "painted"
                QTimer.singleShot(0, self._finish_loading)  # once this card has reached the screen
            return
        if self.city is None:
            super().paintEvent(event)  # simple 2D mode: no 3D city on this computer

    def _frame(self) -> None:
        if getattr(self, "_loading", None):
            return
        now = self._clock.elapsed()
        dt = min(0.05, (now - self._last) / 1000.0) if self._last else 0.016
        self._last = now
        # frame rate for the simple (no 3D) mode; the 3D city counts its own frames
        self._fps_frames = getattr(self, "_fps_frames", 0) + 1
        start = getattr(self, "_fps_start", None)
        if start is None or now - start >= 1000:
            if start is not None:
                self._fps = self._fps_frames * 1000.0 / max(1, now - start)
            self._fps_frames, self._fps_start = 0, now
        self.advance(dt)
        if self.state != "play":
            self._tick_camera(dt)
        if self.city is not None:
            self._sync_city()
            self._refresh_overlay()
        else:
            self.update()

    def _refresh_overlay(self) -> None:
        """Record this frame's 2D layer; repaint the overlay only if it actually looks different.
        Most frames the panels and buttons don't change, and redrawing them (and handing the whole
        layer to the graphics card again) every frame cost more than drawing the 3D city."""
        pic = QPicture()
        self.paint_frame(pic)
        data = pic.data()
        if data != getattr(self, "_hud_data", None):
            self._hud_data = data
            self._hud_pic = pic
            self.overlay.update()

    # -- turn flow ----------------------------------------------------------
    def _begin_turn(self) -> None:
        g = self.game
        rnd = g.round_number
        if (g.current == 0 and rnd > self.flyover_round and (len(g.players) > 1 or rnd % 3 == 1)) and not self.extra_turn:
            # every so often, rise up over the whole city before the next round
            self.flyover_round = rnd
            self.phase = "flyover"
            self.phase_t = 0.0
            self.buttons = []
            sound.play("whoosh")
            self._say(f"Round {rnd} of {g.rounds}!", "#1f6fb8")
            return
        self._start_turn()

    def _start_turn(self) -> None:
        pl = self.game.player
        if pl.in_brig:
            self._show_brig()
            return
        self._await_roll()

    def _throw(self, kind: str, steer: int | None) -> None:
        if self.phase not in ("await_roll", "steer"):
            return
        self.buttons = []
        values = self.game.roll(kind, steer)
        self.roll_value = sum(values)
        self.roll_values = values
        ahead = self.game.player.pos
        landing = []
        for k in range(len(values)):
            for _ in range(2 if k == 0 else 1):  # two squares ahead, then the next one
                ahead = self.game.next_squares(ahead)[0]
            x, z, dx, dz, ox, oz = self._sq_frame(ahead)
            x, z = self._spot(ahead)
            far = -3.0 if ahead < N_SQUARES else -1.0
            a, b = self.rng.uniform(-1.2, 1.2), self.rng.uniform(far, far + 1.1)  # beside the path pawns walk
            landing.append((x + dx * a + ox * b, z + dz * a + oz * b))
        px, _py, pz = self._pawn_m(self.game.current)
        hx, hz = self._heading(self.game.current)
        self.dice_objs = []
        for v, to in zip(values, landing):
            face = face_for(kind, v, self.rng)
            start = (px - hx * 3.0 + self.rng.uniform(-0.6, 0.6), 6.5, pz - hz * 3.0 + self.rng.uniform(-0.6, 0.6))
            self.dice_objs.append({
                "kind": kind, "pos": start, "rot": DIE_TOP[face],
                "anim": {
                    "from": start, "to": to,
                    "axis": _normalize((self.rng.uniform(-1, 1), self.rng.uniform(-1, 1), self.rng.uniform(-1, 1))),
                    "spin": self.rng.uniform(3.5, 5.0) * math.pi,
                    "final": mat_mul(rot_y(self.rng.uniform(0, 2 * math.pi)), DIE_TOP[face]),
                    "bounces": 0,
                },
            })
        self.phase = "rolling"
        self.phase_t = 0.0
        sound.play("dice")

    def _tick_dice(self) -> None:
        u = min(1.0, self.phase_t / 1.35)
        e = 1 - (1 - u) ** 3
        for d in self.dice_objs:
            a = d["anim"]
            if a is None:
                continue
            fx, fy, fz = a["from"]
            lx, lz = a["to"]
            h = (fy - DIE_REST) * (1 - u) ** 2 * abs(math.cos(2.5 * math.pi * u))
            d["pos"] = (lerp(fx, lx, e), DIE_REST + h, lerp(fz, lz, e))
            d["rot"] = mat_mul(a["final"], axis_angle(a["axis"], a["spin"] * (1 - e)))
            for i, mark in enumerate((0.2, 0.6)):
                if a["bounces"] == i and u >= mark:
                    a["bounces"] += 1
                    sound.play("pop")
        if u >= 1.0:
            for d in self.dice_objs:
                d["anim"] = None
            sound.play("click")
            sx, sy = self._screen(*self.dice_objs[-1]["pos"])
            self.float_text(f"{self.roll_value}!", sx, sy - 60, "#ff7a1a", 50)
            pl = self.game.player
            extra = f" ({' + '.join(map(str, self.roll_values))})" if len(self.roll_values) > 1 else ""
            self._say(f"{pl.name} rolled {self.roll_value}{extra}!", pl.color)
            hop_t, hop_h = HOPS[pl.character]
            self._move(1, self.roll_value, hop_t, self._land, hop_h=hop_h)
            self.moving["b"] = BOUNCES[pl.character]

    # -- screen positions of things in the city -------------------------------
    def _screen(self, x: float, y: float, z: float) -> tuple[float, float]:
        if self.city is not None:
            hit = self.city.project(x, y, z)
            if hit is not None:
                s, ox, oy = self._transform()
                return (hit[0] - ox) / s, (hit[1] - oy) / s
        return SCREEN_CENTRE[0], 360.0

    def _square_screen(self, i: int) -> tuple[float, float]:
        x, z = self._spot(i)
        return self._screen(x, BOARD_TOP + 0.8, z)

    def _pot_screen(self) -> tuple[float, float]:
        return self._screen(*POT_XYZ)

    def _sq_frame(self, i: int) -> tuple[float, float, float, float, float, float]:
        """A square's centre (x, z), the way along the path (dx, dz) and the way out of it to the side
        (ox, oz) - for the ring of squares that's out towards the road."""
        if i >= N_SQUARES:
            x, z = SHORTCUT_XZ[i]
            nx, nz = SHORTCUT_XZ.get(next_squares(i)[0]) or square_xz(self.geo, next_squares(i)[0])
            dx, dz = nx - x, nz - z
            n = math.hypot(dx, dz) or 1.0
            dx, dz = dx / n, dz / n
            return x, z, dx, dz, dz, -dx
        x, z = square_xz(self.geo, i)
        side = i // (self.geo.side - 1)
        dx, dz = path_dir(side)
        ox, oz = outward(side)
        return x, z, dx, dz, ox, oz

    def _spot(self, i: int, slot: int = 0, crowd: int = 1) -> tuple[float, float]:
        x, z, dx, dz, ox, oz = self._sq_frame(i)
        if i < N_SQUARES and i % (self.geo.side - 1) == 0:
            if crowd > 1:
                cx, cz = ((-1.4, -1.4), (1.4, -1.4), (-1.4, 1.4), (1.4, 1.4))[slot % 4]
                x, z = x + cx, z + cz
            return x, z
        if i < N_SQUARES:
            x, z = x + ox * 1.2, z + oz * 1.2
        if crowd > 1:
            along, out = ((-1.2, -1.0), (1.2, -1.0), (-1.2, 1.1), (1.2, 1.1))[slot % 4]
            x, z = x + dx * along + ox * out, z + dz * along + oz * out
        return x, z

    def _move(self, direction: int, steps: int, hop_t: float, then, hop_h: float = 0.55) -> None:
        self.phase = "moving"
        self.phase_t = 0.0
        # "to" is the square the current hop goes to - chosen at each fork as the pawn reaches it
        self.moving = {"dir": direction, "left": steps, "t": 0.0, "hop_t": hop_t, "then": then, "h": hop_h,
                       "b": 1, "to": None}
        self.highlight = None

    def _pawn_m(self, idx: int) -> tuple[float, float, float]:
        g = self.game
        pl = g.players[idx]
        if idx == g.current and self.moving is not None:
            m = self.moving
            a = self._spot(pl.pos)
            if m["to"] is None:  # between hops, or waiting at a fork
                return a[0], BOARD_TOP, a[1]
            u = min(1.0, m["t"] / m["hop_t"])
            b = self._spot(m["to"])
            e = ease_in_out(u)
            bounces = m.get("b", 1)
            k = u if bounces > 1 else e
            return lerp(a[0], b[0], k), BOARD_TOP + m["h"] * abs(math.sin(math.pi * u * bounces)), lerp(a[1], b[1], k)
        if idx == g.current and self.flying is not None:
            f = self.flying
            u = min(1.0, f["t"] / f["dur"])
            a = self._spot(f["from"])
            b = self._spot(f["to"])
            e = ease_in_out(u)
            return lerp(a[0], b[0], e), BOARD_TOP + f["h"] * math.sin(math.pi * u), lerp(a[1], b[1], e)
        busy = self.moving is not None or self.flying is not None
        here = [i for i, o in enumerate(g.players) if o.pos == pl.pos and not (busy and i == g.current)]
        x, z = self._spot(pl.pos, here.index(idx) if idx in here else 0, max(1, len(here)))
        return x, BOARD_TOP, z

    def _heading(self, idx: int) -> tuple[float, float]:
        """The way a pawn is going (or would go next)."""
        g = self.game
        pl = g.players[idx]
        if idx == g.current and self.moving is not None and self.moving["to"] is not None:
            a = self._spot(pl.pos)
            b = self._spot(self.moving["to"])
        elif idx == g.current and self.flying is not None:
            a = self._spot(self.flying["from"])
            b = self._spot(self.flying["to"])
        else:
            _x, _z, dx, dz, _ox, _oz = self._sq_frame(pl.pos)
            return dx, dz
        dx, dz = b[0] - a[0], b[1] - a[1]
        n = math.hypot(dx, dz) or 1.0
        return dx / n, dz / n

    # -- forks in the road ------------------------------------------------------
    def _ask_path(self, options: list[int]) -> None:
        self.phase = "choose"
        self.phase_t = 0.0
        self.path_options = options
        colors = ("#2ec97a", "#3a86ff")
        x = SCREEN_CENTRE[0]
        self.buttons = [CanvasButton(QRectF(x - 300 + k * 310, 590, 290, 74), PATH_NAMES.get(opt, "This way"), colors[k],
                                     lambda k=k: self._choose_path(k), icon="➜", size=21)
                        for k, opt in enumerate(options[:2])]
        sound.play("tick")
        self._say(f"{self.game.player.name}, which way?", self.game.player.color)

    def _choose_path(self, k: int) -> None:
        if self.phase != "choose" or self.moving is None:
            return
        self.moving["to"] = self.path_options[min(k, len(self.path_options) - 1)]
        self.buttons = []
        self.phase = "moving"
        sound.play("go")

    # -- the camera -----------------------------------------------------------
    def _sky(self) -> tuple[tuple, tuple, float]:
        a = self.t * 0.06 + 0.3
        return (math.sin(a) * 52.0, 68.0, math.cos(a) * 52.0 - 4.0), SKY_TARGET, 1.2

    def _cam_goal(self) -> tuple[tuple, tuple, float]:
        g = self.game
        ph = self.phase
        if self.state == "intro":
            eye, target, _r = self._sky()
            k = ease_in_out(min(1.0, self.state_t / 2.6))
            return (eye[0] * k, lerp(260.0, eye[1], k), lerp(180.0, eye[2], k)), target, 6.0
        if g is None or ph in ("setup", "over", "flyover") or self.state == "done":
            return self._sky()
        idx = g.current
        x, y, z = self._pawn_m(idx)
        pos = g.players[idx].pos
        _sx, _sz, _dx, _dz, ox, oz = self._sq_frame(pos)
        dx, dz = self._heading(idx)
        if self.map_view:
            return (0.0, 100.0, 17.0), (0.0, 0.0, -1.0), 2.6
        if ph == "choose":
            return ((x - dx * 9.0, BOARD_TOP + 11.0, z - dz * 9.0), (x + dx * 6.0, BOARD_TOP, z + dz * 6.0), 2.4)
        if ph in ("await_roll", "steer", "rolling"):
            # just behind the pawn at street level, looking up the street
            return ((x - dx * 9.0 + ox * 2.2, BOARD_TOP + 5.0, z - dz * 9.0 + oz * 2.2),
                    (x + dx * 6.0, BOARD_TOP + 1.2, z + dz * 6.0), 2.2)
        if ph == "kraken":
            return (BOARD_HALF_M - 6.0, 9.0, -BOARD_HALF_M + 4.0), (BOARD_HALF_M + 6.0, 6.0, -BOARD_HALF_M - 26.0), 2.0
        if ph == "flying":
            return (x * 0.7, y + 18.0, z * 0.7 + 26.0), (x, y, z), 2.6
        if self.moving is not None:
            return ((x - dx * 8.0 + ox * 1.8, BOARD_TOP + 3.6, z - dz * 8.0 + oz * 1.8),
                    (x + dx * 7.0, BOARD_TOP + 1.4, z + dz * 7.0), 3.2)
        # reading a card / watching what happens: from across the street, the pawn and its building
        lx, lz = x - ox * 10.0, z - oz * 10.0  # the building behind this square
        return ((x + ox * 9.0 + dx * 5.0, BOARD_TOP + 4.5, z + oz * 9.0 + dz * 5.0),
                (lx, BOARD_TOP + 6.0, lz), 2.2)

    def _tick_camera(self, dt: float) -> None:
        eye, target, rate = self._cam_goal()
        k = 1 - math.exp(-dt * rate)
        for i in range(3):
            self.cam_eye[i] += (eye[i] - self.cam_eye[i]) * k
            self.cam_target[i] += (target[i] - self.cam_target[i]) * k
        self.cam_eye[1] = max(0.8, self.cam_eye[1])

    # -- pushing the game state into the 3D city ------------------------------
    def _sync_city(self) -> None:
        c = self.city
        c.set_camera(self.cam_eye, self.cam_target)
        g = self.game
        for k in range(4):
            if g is None or k >= len(g.players):
                c.set_pawn(k, False)
                continue
            pl = g.players[k]
            x, y, z = self._pawn_m(k)
            moving = k == g.current and (self.moving is not None or self.flying is not None)
            if moving and pl.character != "crab":
                dx, dz = self._heading(k)
            else:  # facing the street (and Crabby scuttles sideways, of course)
                _x, _z, _dx, _dz, dx, dz = self._sq_frame(pl.pos)
            yaw = math.degrees(math.atan2(dx, dz))
            u = self.moving["t"] / self.moving["hop_t"] if (moving and self.moving is not None and self.moving["to"] is not None) else 0.0
            c.set_pawn(k, True, (x, y, z), yaw, pl.character, pl.color,
                       flap=1.0 if (moving and pl.character == "parrot") else 0.0,
                       spin=-360 * ease_in_out(min(1.0, u)) if pl.character == "monkey" and self.moving is not None and moving else 0.0,
                       scuttle=1.0 if moving else 0.0,
                       active=k == g.current and self.phase in ("await_roll", "steer"),
                       on_base=not (pl.character == "parrot" and y > BOARD_TOP + 0.05),
                       step=(u * self.moving.get("b", 1)) % 1.0 if (moving and self.moving is not None) else 0.0,
                       cheer=max(0.0, 1.0 - (self.t - self.cheer_at.get(k, -99.0)) / 2.2),
                       sad=max(0.0, 1.0 - (self.t - self.sad_at.get(k, -99.0)) / 2.4))
        for k in range(2):
            if k < len(self.dice_objs):
                d = self.dice_objs[k]
                c.set_die(k, True, d["pos"], d["rot"], DIE_KIND_ORDER.index(d["kind"]))
            else:
                c.set_die(k, False)
        for sq in self.squares:
            if sq.kind != "word":
                continue
            state = (sq.level if sq.owner is not None else 0,
                     g.players[sq.owner].color if (g is not None and sq.owner is not None) else "#ffffff")
            if self._lots_shown.get(sq.index) != state:
                self._lots_shown[sq.index] = state
                if state[0]:
                    self.built_at[sq.index] = self.t
                c.set_lot(sq.index, *state)
        if self.highlight is not None and self.highlight >= N_SQUARES:
            x, z = SHORTCUT_XZ[self.highlight]
            c.set_highlight((x, z, 5.4, 5.4))
        elif self.highlight is not None:
            r = self.geo.square_rect(self.highlight)
            x, z = square_xz(self.geo, self.highlight)
            c.set_highlight((x, z, r.width() / 100 * M - 0.15, r.height() / 100 * M - 0.15))
        else:
            c.set_highlight(None)
        # arrows at a fork, glowing markers over the pawns on the map, and the light that follows the play
        arrows = []
        if self.phase == "choose" and g is not None:
            px, pz = self._spot(g.player.pos)
            for k, opt in enumerate(self.path_options[:2]):
                ox, oz = self._spot(opt)
                dx, dz = ox - px, oz - pz
                n = math.hypot(dx, dz) or 1.0
                arrows.append((px + dx / n * 3.2, pz + dz / n * 3.2, math.degrees(math.atan2(dx, dz)),
                               ("#2ec97a", "#3a86ff")[k]))
        c.set_arrows(arrows)
        c.set_beacons(self.map_view)
        if g is not None:
            fx, fy, fz = self._pawn_m(g.current)
        else:
            fx, fy, fz = 0.0, BOARD_TOP, 0.0
        c.set_focus((fx, fy, fz), self.cam_eye, self.cam_target)
        since = self.t - self.kraken_t
        kraken = min(1.0, since / 0.6) * min(1.0, (4.5 - since) / 0.8) if 0 <= since < 4.5 else 0.0
        cheer = max(0.0, 1.0 - (self.t - self.cheer_t) / 2.6)
        erupt = max(0.0, 1.0 - (self.t - self.erupt_t) / 6.0)
        c.set_fx(kraken, cheer, erupt, g.pot if g is not None else POT_START)

    # -- the map view and night mode ---------------------------------------------
    MAP_PHASES = ("await_roll", "steer", "choose")

    def _map_rect(self) -> QRectF:
        return QRectF(W - 150, 108, 136, 46)

    def _night_rect(self) -> QRectF:
        return QRectF(W - 150, 160, 136, 46)

    def _toggle_map(self) -> None:
        if self.game is None or (not self.map_view and self.phase not in self.MAP_PHASES):
            return
        self.map_view = not self.map_view
        sound.play("whoosh")

    def _toggle_night(self) -> None:
        self.night = not self.night
        sound.play("flip")
        if self.city is not None:
            self.city.set_night(self.night)

    def _celebrate(self, idx: int | None = None) -> None:
        self.cheer_at[self.game.current if idx is None else idx] = self.t

    def _glum(self, idx: int | None = None) -> None:
        self.sad_at[self.game.current if idx is None else idx] = self.t

    # -- mini-games cover the city while they're on ----------------------------
    def _hide_city(self, hidden: bool) -> None:
        if self.city is not None:
            self.city.setVisible(not hidden)
            self.overlay.setVisible(not hidden)

    # -- input ------------------------------------------------------------------
    def click(self, x: float, y: float) -> None:
        if getattr(self, "_loading", None):
            return
        if self.game is not None and self._map_rect().contains(x, y) and (self.map_view or self.phase in self.MAP_PHASES):
            self._toggle_map()
            return
        if self._night_rect().contains(x, y):
            self._toggle_night()
            return
        if self.phase == "setup":
            for i, r in enumerate(self._setup_rects()):
                if r.contains(x, y):
                    sound.play("click")
                    self._setup(i + 1)
                    return
        elif self.phase == "pick":
            for i, r in enumerate(self._pick_rects()):
                if r.contains(x, y):
                    self._pick_character(i)
                    return
        elif self.phase == "await_roll":
            for kind, r in self._tray_rects():
                if r.contains(x, y):
                    self._pick_die(kind)
                    return
            for d in self.dice_objs:
                sx, sy = self._screen(*d["pos"])
                if math.hypot(x - sx, y - sy) < 60:
                    self._roll()
                    return

    # -- drawing (the 2D layer) -------------------------------------------------
    def draw_game(self, p: QPainter) -> None:
        if self.city is None:
            g = QLinearGradient(0, 0, 0, 680)
            g.setColorAt(0, QColor("#a9dcff"))
            g.setColorAt(1, QColor("#e6f6ff"))
            p.fillRect(QRectF(-2000, -2000, 5000, 5000), g)
            text(p, "The 3D city can't start on this computer - playing the simple version.", W / 2, 660, 14,
                 "#6b5ca5", bold=False, max_w=900)
        if self.map_view and self.game is not None:
            self._draw_map_overlay(p)
        if self.game is not None:
            self._draw_panels(p)
        self._draw_fps(p)
        self._draw_view_buttons(p)
        self._draw_banner(p)
        if self.phase == "flyover":
            self._draw_round_title(p)
        self._draw_flights(p)
        if self.phase == "setup" and self.state == "play":
            self._draw_setup(p)
        elif self.phase == "pick" and self.state == "play":
            self._draw_pick(p)
        elif self.phase == "await_roll" and self.game is not None:
            self._draw_tray(p)
        elif self.phase == "word":
            self._draw_word_card(p)
        elif self.phase == "map":
            self._draw_map_card(p)
        elif self.phase == "chest":
            self._draw_chest_card(p)
        elif self.phase == "brig":
            self._draw_brig_card(p)
        elif self.phase == "prize":
            self._draw_prize_card(p)
        elif self.phase == "game_intro":
            self._draw_game_card(p)

    def _draw_view_buttons(self, p: QPainter) -> None:
        can_map = self.game is not None and (self.map_view or self.phase in self.MAP_PHASES)
        for r, label, on, enabled in ((self._map_rect(), "Close map" if self.map_view else "Map", self.map_view, can_map),
                                      (self._night_rect(), "Day" if self.night else "Night", self.night, True)):
            if not enabled:
                continue
            rounded(p, r.translated(0, 4), 18, QColor(0, 0, 0, 50))
            rounded(p, r, 18, "#ffd60a" if on else QColor(255, 255, 255, 230), INK, 2.5)
            if label.endswith("map") or label == "Map":
                q = QRectF(r.left() + 12, r.top() + 11, 26, 24)
                rounded(p, q, 4, "#fff3d6", INK, 2)
                p.setPen(QPen(QColor("#a0522d"), 2, Qt.DashLine))
                p.drawLine(QPointF(q.left() + 4, q.bottom() - 5), QPointF(q.right() - 6, q.top() + 6))
                star(p, q.right() - 6, q.top() + 6, 5, "#e63946", None, 0)
            elif self.night:
                circle(p, r.left() + 25, r.center().y(), 10, "#ffd43b", INK, 2)
            else:
                circle(p, r.left() + 25, r.center().y(), 10, "#3a3550", INK, 2)
                circle(p, r.left() + 30, r.center().y() - 4, 8, QColor(255, 255, 255, 230) if not on else "#ffd60a")
            text(p, label, r.left() + 82, r.center().y(), 16, INK, max_w=86)

    def _draw_map_overlay(self, p: QPainter) -> None:
        g = self.game
        # name tags over every pawn
        for i, pl in enumerate(g.players):
            x, y, z = self._pawn_m(i)
            sx, sy = self._screen(x, y + 9.0, z)
            sy -= 34 * sum(1 for o in g.players[:i] if o.pos == pl.pos)  # stack the tags of pawns sharing a square
            label = pl.name
            w = max(90.0, len(label) * 11.0 + 30)
            r = QRectF(sx - w / 2, sy - 40, w, 30)
            rounded(p, r, 15, QColor(255, 255, 255, 235), pl.color, 3)
            text(p, label, sx, sy - 25, 15, INK, max_w=w - 12)
        # this game's word practice so far
        words = g.words_by_need()[::-1]
        words.sort(key=lambda w: -g.word_seen.get(w, 0))
        rows = words[:12]
        box = QRectF(W - 262, 222, 248, 54 + 30 * len(rows))
        rounded(p, box, 20, QColor(255, 255, 255, 235), INK, 3)
        text(p, "Words practised", box.center().x(), box.top() + 24, 18, "#1f6fb8")
        top = max(1, max(g.word_seen.values(), default=1))
        for k, w in enumerate(rows):
            y = box.top() + 56 + k * 30
            seen, right = g.word_seen.get(w, 0), g.word_right.get(w, 0)
            text(p, w, box.left() + 16, y, 15, INK if seen else "#9a94b0", align="left", max_w=92)
            bar = QRectF(box.left() + 112, y - 9, 96, 18)
            rounded(p, bar, 9, "#eceaf4")
            if seen:
                rounded(p, QRectF(bar.left(), bar.top(), max(18.0, bar.width() * seen / top), bar.height()), 9, "#2ec97a")
            text(p, str(right), box.right() - 18, y, 15, "#2ec97a" if right else "#9a94b0")
        text(p, "Tap Close map (or press M) to go back", SCREEN_CENTRE[0], 655, 15, "#ffffff", INK, 4)

    def _draw_fps(self, p: QPainter) -> None:
        """Frames per second, top right under the round counter (20+ is fine for this game)."""
        if self.city is not None:
            fps, step = self.city.fps, self.city.quality
        else:
            fps, step = self._fps, 0
        if fps <= 0:
            return
        col = "#2ec97a" if fps >= 28 else "#ffb703" if fps >= 18 else "#ff5d73"
        # how far it has stepped down to keep up: fast = no shadows, then fast+ = drawn smaller
        label = f"{fps:.0f} FPS" + ("", "  fast", "  fast+", "  fast++")[step]
        w = 120 if not step else 160
        r = QRectF(W - 14 - w, 70, w, 30)
        rounded(p, r, 15, QColor(255, 255, 255, 215), INK, 2)
        circle(p, r.left() + 16, r.center().y(), 6, col, INK, 1.5)
        text(p, label, r.left() + 30, r.center().y(), 14, INK, align="left")

    def _draw_round_title(self, p: QPainter) -> None:
        k = ease_out_back(min(1.0, self.phase_t * 2.5))
        fade = min(1.0, (3.4 - self.phase_t) * 3)
        if fade <= 0:
            return
        p.save()
        p.setOpacity(max(0.0, fade))
        p.translate(SCREEN_CENTRE[0], 330)
        p.scale(k, k)
        text(p, f"ROUND {self.game.round_number}", 0, 0, 84, "#ffcc33", INK, 12)
        text(p, "Look at the whole city!", 0, 70, 26, WHITE, INK, 6)
        p.restore()

    # The board picture laid in the town square (texture space 0..980, 1 unit = 2 cm)
    def _board_texture(self) -> QImage:
        if self._board_img is None:
            size = int(self.geo.tex * self.TEX_SCALE)
            img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
            img.fill(QColor("#e9dfcc"))
            bp = QPainter(img)
            bp.setRenderHint(QPainter.Antialiasing)
            bp.setRenderHint(QPainter.TextAntialiasing)
            bp.scale(self.TEX_SCALE, self.TEX_SCALE)
            self._draw_plaza(bp)
            for sq in self.squares:
                if sq.index < N_SQUARES:
                    self._draw_square(bp, sq)
                else:
                    self._draw_shortcut_square(bp, sq)
            bp.setPen(QPen(INK, 5))
            bp.setBrush(Qt.NoBrush)
            bp.drawRect(QRectF(0, 0, self.geo.tex, self.geo.tex))
            bp.end()
            self._board_img = img
        return self._board_img

    def _tex(self, x: float, z: float) -> QPointF:
        """World metres -> board picture coordinates."""
        return QPointF(x / M * 100 + self.geo.tex / 2, z / M * 100 + self.geo.tex / 2)

    def _draw_plaza(self, p: QPainter) -> None:
        tex = self.geo.tex
        unit = 100.0 / M  # texture units per metre
        plot = PLOT_DEPTH * unit
        tile = TILE_DEPTH * unit
        ring = QRectF(tile, tile, tex - 2 * tile, tex - 2 * tile)
        p.fillRect(ring, QColor("#cfc6b4"))  # the pavement the plots stand on
        # one plot behind every square (not the corners or chests, where the rows turn, nor the
        # mini-game squares, where the shortcuts lead into town)
        for sq in self.squares[:N_SQUARES]:
            side, pos = divmod(sq.index, self.geo.side - 1)
            if pos == 0 or sq.kind in ("chest", "game"):
                continue
            r = self.geo.square_rect(sq.index)
            ox, oz = outward(side)
            cx, cy = r.center().x() - ox * (tile / 2 + plot / 2), r.center().y() - oz * (tile / 2 + plot / 2)
            pw, ph = (r.width(), plot) if side in (0, 2) else (plot, r.height())
            pr = QRectF(cx - pw / 2, cy - ph / 2, pw, ph)
            fill = "#a5d99f" if sq.kind == "word" else "#bdb3a1"
            rounded(p, pr.adjusted(3, 3, -3, -3), 8, fill, None)
            if sq.kind == "word":
                p.setPen(QPen(QColor(GROUP_COLORS[sq.group]), 6))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(pr.adjusted(6, 6, -6, -6), 8, 8)
        # the town square in the middle
        half = PLAZA_HALF_M * unit
        c = tex / 2
        plaza = QRectF(c - half, c - half, 2 * half, 2 * half)
        p.fillRect(plaza, QColor("#efe6d4"))
        p.setPen(QPen(QColor("#d8ccb4"), 1.5))
        n = 18
        for k in range(1, n):
            p.drawLine(QPointF(plaza.left() + k * plaza.width() / n, plaza.top()), QPointF(plaza.left() + k * plaza.width() / n, plaza.bottom()))
            p.drawLine(QPointF(plaza.left(), plaza.top() + k * plaza.height() / n), QPointF(plaza.right(), plaza.top() + k * plaza.height() / n))
        # flower beds and lawns in the four corners of the square
        for qx, qz in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
            q = self._tex(qx * 9.0, qz * 9.0)
            p.setPen(QPen(QColor("#5aa85a"), 3))
            p.setBrush(QColor("#a5d99f"))
            p.drawRoundedRect(QRectF(q.x() - 85, q.y() - 85, 170, 170), 30, 30)
            for k in range(10):
                a = k * 2 * math.pi / 10
                circle(p, q.x() + math.cos(a) * 70, q.y() + math.sin(a) * 70, 7, ("#ff6b6b", "#ffd43b", "#ff8cc6", "#b388ff")[k % 4], INK, 1.2)
        # the cobbled shortcut streets: one north-south, one east-west
        reach = (BOARD_HALF_M - TILE_DEPTH) * unit + 6
        width = 7.0 * unit
        for rect in (QRectF(c - width / 2, c - reach, width, 2 * reach), QRectF(c - reach, c - width / 2, 2 * reach, width)):
            p.setPen(QPen(QColor("#9c8e74"), 3))
            p.setBrush(QColor("#c9b892"))
            p.drawRect(rect)
        p.setPen(QPen(QColor(150, 130, 100, 120), 1.5))
        for k in range(-60, 61):
            d = k * 6.0
            p.drawLine(QPointF(c - width / 2, c + d), QPointF(c + width / 2, c + d))
            p.drawLine(QPointF(c + d, c - width / 2), QPointF(c + d, c + width / 2))
        f = self._tex(*FOUNTAIN_POS)
        p.setPen(QPen(QColor("#c9b994"), 3))
        p.setBrush(QColor("#ddd0b5"))
        p.drawEllipse(f, 80, 80)
        self._draw_title(p, c, plaza.bottom() - 30)

    def _draw_shortcut_square(self, p: QPainter, sq: Square) -> None:
        x, z, dx, dz, _ox, _oz = self._sq_frame(sq.index)
        q = self._tex(x, z)
        p.save()
        p.translate(q)
        size = 92.0
        local = QRectF(-size / 2, -size / 2, size, size)
        fills = {"star": "#fff3b0", "chest": "#ffe9c7", "fountain": "#c9f2ff", "map": "#f4dcae"}
        rounded(p, local, 12, fills[sq.kind], INK, 3)
        if sq.kind == "star":
            star(p, 0, -8, 28, "#ffcc33", INK, 3)
            self._label(p, f"STAR +{STAR_GOLD}", 0, 32, 15, "#c2410c")
        elif sq.kind == "fountain":
            for k in range(5):
                a = -math.pi / 2 + (k - 2) * 0.45
                circle(p, math.cos(a) * 20, -6 + math.sin(a) * 20, 6, "#4cc3f0", INK, 1.5)
            circle(p, 0, 4, 14, "#8fd3ff", INK, 2)
            self._label(p, "MAGIC DICE", 0, 32, 14, "#1f6fb8")
        elif sq.kind == "chest":
            self._icon_chest(p, QRectF(-46, -40, 92, 92))
        else:
            self._icon_map(p, QRectF(-46, -50, 92, 100))
        # arrows on the ground showing the way(s) out
        for nxt in next_squares(sq.index):
            nx, nz = SHORTCUT_XZ.get(nxt) or square_xz(self.geo, nxt)
            ax, az = nx - x, nz - z
            n = math.hypot(ax, az) or 1.0
            ax, az = ax / n, az / n
            tip = QPointF(ax * 58, az * 58)
            poly(p, [tip, QPointF(ax * 44 - az * 10, az * 44 + ax * 10), QPointF(ax * 44 + az * 10, az * 44 - ax * 10)],
                 "#ff7a1a", INK, 1.5)
        p.restore()

    def _draw_square(self, p: QPainter, sq: Square) -> None:
        r = self.geo.square_rect(sq.index)
        side = side_of(sq.index)
        p.save()
        p.translate(r.center())
        p.rotate((0, 90, 180, 270)[side])
        corner = sq.index % (SIDE - 1) == 0
        w, h = (140.0, 140.0) if corner else (100.0, 140.0)
        local = QRectF(-w / 2 + 3, -h / 2 + 3, w - 6, h - 6)
        fills = {"word": "#fffaf0", "map": "#f4dcae", "game": "#e6dcff", "chest": "#ffe9c7", "start": "#c9f2ff",
                 "brig": "#dde1ea", "bay": "#ffe7a3", "kraken": "#e3d6fb"}
        rounded(p, local, 10, fills[sq.kind], INK, 3)
        if sq.kind == "word":
            rounded(p, QRectF(local.left() + 4, local.top() + 4, local.width() - 8, 26), 7, GROUP_COLORS[sq.group], INK, 2)
            path, _w = self._tpath(sq.word, 34, local.width() - 12)
            self._fill_path(p, path, 0, 4, INK)
            _coin(p, -15, 44, 10)
            self._label(p, str(PRICES[side]), 8, 44, 20, "#8a5a2b")
        elif sq.kind == "map":
            self._icon_map(p, QRectF(-50, -60, 100, 140))
        elif sq.kind == "game":
            self._icon_game(p, QRectF(-50, -50, 100, 120))
        elif sq.kind == "chest":
            self._icon_chest(p, QRectF(-50, -45, 100, 115))
        else:
            self._draw_corner(p, sq.kind, local)
        p.restore()

    def _setup(self, n: int) -> None:
        """How many are playing - then each picks their pirate (the character select screen)."""
        if self.phase != "setup":
            return
        self.pick_n = n
        self.picks: list[str] = []
        self.phase = "pick"
        self.phase_t = 0.0
        sound.play("click")

    def _pick_names(self) -> list[str]:
        return [self.player_name or "Player 1"] + [f"Player {i + 1}" for i in range(1, self.pick_n)]

    def _pick_rects(self) -> list[QRectF]:
        return [QRectF(W / 2 - 300 + i * 152, 250, 136, 214) for i in range(len(CHARACTERS))]

    def _pick_character(self, k: int) -> None:
        if self.phase != "pick" or not 0 <= k < len(CHARACTERS):
            return
        choice = CHARACTERS[k]
        if choice in self.picks:
            sound.play("bad")
            return
        self.picks.append(choice)
        sound.play("pop")
        r = self._pick_rects()[k]
        self.burst(r.center().x(), r.center().y(), [PLAYER_COLORS[len(self.picks) - 1], "#ffd43b", "#ffffff"], 18, shape="star", size=10)
        if len(self.picks) < self.pick_n:
            self.phase_t = 0.0
            return
        n = self.pick_n
        self.game = OpolyGame(self.words, n, self._pick_names(), self.rng, squares=self.squares, characters=self.picks)
        self.coin_shown = [float(START_GOLD)] * n
        sound.play("fanfare")
        self._begin_turn()

    def hud_text(self) -> str:
        if self.game is None:
            return ""
        return f"Round {self.game.round_number} / {self.game.rounds}"

    # -- turn flow ----------------------------------------------------------
    def _await_roll(self) -> None:
        self.phase = "await_roll"
        self.phase_t = 0.0
        pl = self.game.player
        self.die_choice = "normal"
        multi = len(self.game.players) > 1
        self._say(f"{pl.name}'s turn - pick a die and roll!" if multi else "Pick a die and roll!", pl.color)
        self.buttons = [CanvasButton(QRectF(14, 592, 200, 74), "Roll!", "#ff7a1a", self._roll, size=28)]

    def _tray_rects(self) -> list[tuple[str, QRectF]]:
        if self.game is None:
            return []
        pl = self.game.player
        kinds = ["normal"] + [k for k in SPECIAL_DICE if pl.dice.get(k)]
        return [(kind, QRectF(232 + i * 116, 594, 106, 72)) for i, kind in enumerate(kinds)]

    def _pick_die(self, kind: str) -> None:
        if self.phase == "await_roll" and kind != self.die_choice:
            self.die_choice = kind
            sound.play("click")

    def _roll(self) -> None:
        if self.phase != "await_roll":
            return
        if self.die_choice == "steer":
            self.phase = "steer"
            self.phase_t = 0.0
            self._say("Steering die: pick how far to sail!", "#1b6e3a")
            self.buttons = [CanvasButton(QRectF(232 + i * 92, 594, 80, 72), str(i + 1), "#2ec4b6",
                                         lambda v=i + 1: self._throw("steer", v), size=32) for i in range(6)]
            return
        self._throw(self.die_choice, None)

    def _land(self) -> None:
        g = self.game
        sq = g.square_here()
        pl = g.player
        self.highlight = sq.index
        if sq.kind == "word":
            self._show_word(sq)
        elif sq.kind == "map":
            self._show_map()
        elif sq.kind == "game":
            self._show_game_intro()
        elif sq.kind in ("chest", "star", "fountain"):
            self._show_chest(sq.kind)
        elif sq.kind == "bay":
            amount = g.collect_pot()
            self.cheer_t = self.t
            self._celebrate()
            sound.play("fanfare")
            self._fly_coins(self._pot_screen(), self._panel_pos(g.current), amount)
            self._say(f"Treasure Bay! {pl.name} scoops up {amount} gold!", "#c2410c")
            self._after(1.8)
        elif sq.kind == "kraken":
            self._kraken()
        elif sq.kind == "brig":
            self._say("Just visiting the brig!", "#55607a")
            self._after(1.0)
        else:
            self._say(f"Home port! {SALARY} gold for landing here.", "#1f6fb8")
            self._after(1.0)

    # word squares: buy, build, pay rent
    def _yes_no(self, on_answer, yes: str = "Got it!") -> None:
        x = SCREEN_CENTRE[0]
        self.buttons = [
            CanvasButton(QRectF(x - 240, 488, 220, 72), yes, "#2ec97a", lambda: on_answer(True), icon="✓", size=24),
            CanvasButton(QRectF(x + 20, 488, 220, 72), "Not yet", "#ff8a5b", lambda: on_answer(False), icon="↺", size=22),
        ]

    def _one_button(self, label: str, action, color: str = "#2ec97a") -> None:
        x = SCREEN_CENTRE[0]
        self.buttons = [CanvasButton(QRectF(x - 120, 488, 240, 72), label, color, action, size=24)]

    def _show_word(self, sq: Square) -> None:
        self.phase = "word"
        self.phase_t = 0.0
        self.word_square = sq
        self.word = sq.word
        sound.play("flip")
        self._yes_no(self._answer_word)

    def _answer_word(self, ok: bool) -> None:
        if self.phase != "word":
            return
        g = self.game
        sq = self.word_square
        pl = g.player
        res = g.answer_word(ok)
        g.note_word(sq.word, ok)
        self.buttons = []
        sx, sy = self._square_screen(sq.index)
        if ok:
            self.good(sx, sy - 20, f"+{READ_BONUS} gold")
            self._fly_coins((sx, sy), self._panel_pos(g.current), READ_BONUS)
        if ok:
            self._celebrate()
        if res["bought"] or res["built"]:
            self.cheer_t = self.t
        if res["bought"]:
            self.built_at[sq.index] = self.t
            sound.play("buy")
            self.burst(sx, sy, [pl.color, "#ffd43b", "#ffffff"], 36, shape="star", size=10)
            self._fly_coins(self._panel_pos(g.current), (sx, sy), res["cost"], delay=0.3)
            msg = f"{pl.name} bought '{sq.word}' and built a house!"
            if res["full_set"]:
                msg = "Full colour set! Rent doubles on both!"
                sound.play("fanfare")
                self.erupt_t = self.t
                self.burst(sx, sy, ["#ffd43b", "#ffffff", GROUP_COLORS[sq.group]], 50, shape="star", size=11)
            self._say(msg, pl.color)
            self._after(1.8)
        elif res["built"]:
            self.built_at[sq.index] = self.t
            sound.play("build")
            self._fly_coins(self._panel_pos(g.current), (sx, sy), res["cost"], delay=0.3)
            if res["built"] == MAX_LEVEL:
                self.erupt_t = self.t
                sound.play("fanfare")
                self.burst(sx, sy, ["#ffd43b", "#ffffff", pl.color], 50, shape="star", size=11)
                self._say(f"{pl.name} built a CASTLE!", pl.color)
            else:
                self._say(f"{pl.name} built a {LEVEL_NAMES[res['built']]}!", pl.color)
            self._after(1.8)
        elif res["rent_to"] is not None:
            owner = g.players[res["rent_to"]]
            if res["shield"]:
                sound.play("powerup")
                self._say(f"Magic shell! {pl.name} pays no rent!", "#d0549c")
            else:
                sound.play("pay")
                self._glum()
                self._celebrate(res["rent_to"])
                self._fly_coins(self._panel_pos(g.current), self._panel_pos(res["rent_to"]), res["rent"])
                half = " (half, for reading it!)" if ok else ""
                self._say(f"{pl.name} pays {owner.name} {res['rent']} gold{half}", owner.color)
            self._after(1.8)
        elif ok and res["short"]:
            self._say("Great reading! Save up more gold to buy it.", "#6b5ca5")
            self._after(1.4)
        elif ok:
            self._say("Great reading!", pl.color)
            self._after(1.2)
        else:
            sound.play("click")
            self._say("Nearly! We'll practise that one again.", "#6b5ca5")
            self._after(1.0)

    # map cards
    def _show_map(self) -> None:
        self.card = self.game.draw_card()
        card, word = self.card
        self.word = word
        self.phase = "map"
        self.phase_t = 0.0
        sound.play("flip")
        if card.kind == "challenge":
            self._yes_no(self._answer_map)
        else:
            self._one_button("Okay..." if card.kind in ("tax", "storm") else "Hooray!", lambda: self._answer_map(True))

    def _answer_map(self, ok: bool) -> None:
        if self.phase != "map":
            return
        g = self.game
        card, _word = self.card
        pl = g.player
        from_pos = pl.pos
        self.buttons = []
        res = g.resolve_card(card, ok)
        if card.kind == "challenge":
            g.note_word(_word, ok)
        here = self._square_screen(from_pos)
        if card.kind == "home":
            self._fly_coins(self._square_screen(SET_SAIL), self._panel_pos(g.current), res["gold"], delay=0.8)
            self._fly_to(from_pos, SET_SAIL, 1.8, 9.0, lambda: (self._say(f"Home to SET SAIL! +{SALARY} gold", "#1f6fb8"),
                                                              self._after(1.0)))
            return
        if card.kind == "storm":
            sound.play("whoosh")
            self.shake = 0.3
            self._say("Whoosh! Blown back 3...", "#55607a")
            hop_t, _h = HOPS[pl.character]
            self._event(0.5, lambda: self._move(-1, 3, hop_t, self._land, hop_h=0.4))
            return
        if card.kind == "again":
            self.extra_turn = True
            sound.play("go")
            self._say("Roll again!", pl.color)
        elif card.kind in ("die", "shield"):
            sound.play("powerup")
            label = f"+1 {DICE[card.die].name} die!" if card.kind == "die" else "+1 shell shield!"
            self.float_text(label, here[0], here[1] - 40, "#1f6fb8", 30)
            self.burst(here[0], here[1], ["#8fd3ff", "#ffffff", "#ffd43b"], 30, shape="star", size=9)
        elif card.kind == "tax":
            sound.play("pay")
            self._glum()
            self._fly_coins(self._panel_pos(g.current), self._pot_screen(), res["paid"])
        elif card.kind == "party":
            sound.play("fanfare")
            for i in res["from"]:
                self._fly_coins(self._panel_pos(i), self._panel_pos(g.current), card.gold)
        elif res["gold"]:
            sound.play("good")
            self._celebrate()
            self._fly_coins(here, self._panel_pos(g.current), res["gold"])
        elif not ok:
            sound.play("click")
        self._after(1.3)

    # chests and prizes
    def _show_chest(self, kind: str = "chest") -> None:
        """A chest, a star square or the wishing fountain: read the (least practised) word for a reward."""
        self.read_kind = kind
        self.word = self.game.pick_word()
        self.phase = "chest"
        self.phase_t = 0.0
        sound.play("flip")
        self._yes_no(self._answer_chest, yes="Got it!")

    def _answer_chest(self, ok: bool) -> None:
        if self.phase != "chest":
            return
        self.buttons = []
        g = self.game
        g.note_word(self.word, ok)
        kind = getattr(self, "read_kind", "chest")
        if kind == "star":
            gold = g.star(ok)
            if gold:
                self._celebrate()
                sound.play("star")
                here = self._square_screen(g.player.pos)
                self.burst(here[0], here[1], ["#ffd43b", "#ffffff", "#ff9f1c"], 40, shape="star", size=10)
                self._fly_coins(here, self._panel_pos(g.current), gold)
                self._say(f"Star square! +{gold} gold for reading '{self.word}'", "#c2410c")
                self._after(1.4)
            else:
                sound.play("click")
                self._say("Nearly! That one will come round again.", "#6b5ca5")
                self._after(1.0)
            return
        if kind == "fountain":
            die = g.fountain(ok)
            if die is None:
                sound.play("click")
                self._say("The fountain sparkles... try again next time!", "#6b5ca5")
                self._after(1.0)
            else:
                self._show_prize("YOUR WISH CAME TRUE!", die=die)
            return
        if ok:
            g.player.words_read += 1
        prize = g.open_chest(ok)
        if prize is None:
            sound.play("click")
            self._say("The chest stays locked... next time!", "#6b5ca5")
            self._after(1.0)
            return
        self._show_prize("THE CHEST OPENS!", gold=3 if prize == "gold" else 0,
                         die=prize if prize in DICE else None, shield=prize == "shield")

    def _show_prize(self, title: str, gold: int = 0, die: str | None = None, shield: bool = False,
                    note: str = "") -> None:
        self._celebrate()
        self.prize = {"title": title, "gold": gold, "die": die, "shield": shield, "note": note}
        self.phase = "prize"
        self.phase_t = 0.0
        sound.play("powerup")
        cx, cy = SCREEN_CENTRE[0], 300
        self.burst(cx, cy - 40, ["#ffd43b", "#ffffff", "#8fd3ff", "#ff9ecf"], 50, shape="star", size=11)
        self._one_button("Hooray!", self._close_prize)

    def _close_prize(self) -> None:
        if self.phase != "prize":
            return
        self.buttons = []
        if self.prize and self.prize["gold"]:
            self._fly_coins((SCREEN_CENTRE[0], 330), self._panel_pos(self.game.current), self.prize["gold"])
        self.prize = None
        self._after(0.8)

    # the brig
    def _show_brig(self) -> None:
        self.word = self.game.pick_word()
        self.phase = "brig"
        self.phase_t = 0.0
        self.highlight = BRIG
        sound.play("flip")
        self._yes_no(self._answer_brig)

    def _answer_brig(self, ok: bool) -> None:
        if self.phase != "brig":
            return
        self.buttons = []
        g = self.game
        g.note_word(self.word, ok)
        if ok:
            g.player.words_read += 1
        if g.escape_brig(ok):
            sound.play("good")
            self._celebrate()
            self._say("You picked the lock! Roll to sail away.", g.player.color)
            self._event(0.8, self._await_roll)
        else:
            sound.play("click")
            self._say("Stuck in the brig this turn - out next time!", "#55607a")
            self._after(1.2)

    # the Kraken
    def _kraken(self) -> None:
        self.phase = "kraken"
        self.phase_t = 0.0
        self.kraken_t = self.t
        self.shake = 0.5
        sound.play("kraken")
        self._say("The KRAKEN rises from the deep!", "#6d28d9")

    def _kraken_strikes(self) -> None:
        g = self.game
        self._glum()
        if g.kraken() == "shield":
            sound.play("powerup")
            self._say("Your magic shell scares the Kraken away!", "#d0549c")
            self._after(1.4)
            return
        sound.play("splash")
        self._fly_to(KRAKEN, BRIG, 2.4, 16.0, lambda: (self._say("Into the brig! Read a word next turn to escape.",
                                                                  "#55607a"), sound.play("bad"), self._after(1.6)))

    def _fly_to(self, a: int, b: int, dur: float, h: float, then) -> None:
        self.flying = {"from": a, "to": b, "t": 0.0, "dur": dur, "h": h}
        self.fly_then = then
        self.highlight = b
        self.phase = "flying"
        self.phase_t = 0.0
        sound.play("whoosh")

    # mini-games
    def _show_game_intro(self) -> None:
        keys = [k for k in quick_game_keys() if k != self.last_mini]
        self.mini_key = self.rng.choice(keys)
        self.last_mini = self.mini_key
        self.phase = "game_intro"
        self.phase_t = 0.0
        sound.play("fanfare")
        self._one_button("Play!", self._start_mini, "#7c3aed")

    def _start_mini(self) -> None:
        if self.phase != "game_intro":
            return
        self.buttons = []
        self.mini = make_quick_game(self.mini_key, self.game.words_by_need(), self.rng, self._mini_finished, parent=self)
        self.mini.setGeometry(self.rect())
        self._hide_city(True)
        self.mini.show()
        self.mini.raise_()
        self.mini.setFocus()
        self.phase = "minigame"
        self.phase_t = 0.0
        self._timer.stop()

    def _mini_finished(self, score: float, lines: list[str], stars: int) -> None:
        mini = self.mini
        if mini is None or self.game is None:
            return
        res = self.game.mini_reward(stars)
        self.mini_result = res
        if stars >= 2:
            self.cheer_t = self.t + 1.0
            self.cheer_at[self.game.current] = self.t + 1.0
        prize = f"You win {res['gold']} gold" + (f" and a {DICE[res['die']].name} die!" if res["die"] else "!")
        mini.result_lines = list(lines[:2]) + [prize]
        mini.overlay_buttons = [CanvasButton(QRectF(W / 2 - 170, 495, 340, 74), "Back to the island", "#0b7a75",
                                             self._mini_back, icon="⚓", size=24)]

    def _mini_back(self) -> None:
        mini, self.mini = self.mini, None
        if mini is not None:
            mini.stop()
            mini.hide()
            mini.deleteLater()
        self._hide_city(False)
        self.setFocus()
        self._timer.start(16)
        res = getattr(self, "mini_result", None) or {"gold": 0, "die": None}
        self._show_prize("MINI-GAME PRIZE!", gold=0, die=res["die"],
                         note=f"+{res['gold']} gold")
        self._fly_coins((SCREEN_CENTRE[0], 330), self._panel_pos(self.game.current), res["gold"], delay=0.3)

    def stop(self) -> None:
        if self.mini is not None:
            self.mini.stop()
        super().stop()

    def _end_turn(self) -> None:
        extra, self.extra_turn = self.extra_turn, False
        self.game.end_turn(extra)
        self.highlight = None
        if self.game.done:
            self._finish_game()
        else:
            self._begin_turn()

    def _finish_game(self) -> None:
        g = self.game
        worth = [g.net_worth(i) for i in range(len(g.players))]
        covered, n = g.words_practised(), len(g.words)
        reads = sum(g.word_seen.values())
        practice = (f"All {n} words practised - {reads} reads!" if covered == n
                    else f"{covered} of {n} words practised - {reads} reads")
        if len(g.players) == 1:
            lines = [f"{worth[0]} gold of treasure! {len(g.owned(0))} squares owned, {g.buildings(0)} buildings", practice]
        else:
            win = g.winners()
            if len(win) == 1:
                lines = [f"{g.players[win[0]].name} is the richest pirate: {worth[win[0]]} gold!"]
            else:
                lines = ["It's a tie: " + " & ".join(g.players[i].name for i in win) + "!"]
            awards = [f"{label} +{value}: {g.players[i].name}" for i in range(len(g.players)) for label, value in g.bonuses(i)]
            if awards:
                lines.append("Bonuses - " + ", ".join(awards[:3]))
            lines.append(practice)
        self.phase = "over"
        self.buttons = []
        self.finish(worth[0], lines)

    # -- coins flying about ---------------------------------------------------
    def _panel_pos(self, i: int) -> tuple[float, float]:
        return 44.0, 76 + i * 92 + 41.0

    def _fly_coins(self, a, b, n: int, delay: float = 0.0) -> None:
        for i in range(max(0, min(int(n), 12))):
            self.flights.append({"a": a, "b": b, "t": -delay - i * 0.08, "dur": 0.7, "arc": self.rng.uniform(50, 110)})

    def _tick_flights(self, dt: float) -> None:
        if not self.flights:
            return
        for f in self.flights:
            f["t"] += dt
        landed = [f for f in self.flights if f["t"] >= f["dur"]]
        if landed:
            self.flights = [f for f in self.flights if f["t"] < f["dur"]]
            if self.t - self._last_coin_sound > 0.06:
                self._last_coin_sound = self.t
                sound.play("coin")

    def _gold_fx(self, square_index: int, gold: int) -> None:
        sx, sy = self._square_screen(square_index)
        sound.play("coin")
        self.burst(sx, sy - 10, ["#ffd43b", "#ffcc33", "#fff3b0"], 16 + 4 * gold, shape="dot", size=8)
        self.float_text(f"+{gold} gold", sx, sy - 40, "#e0a100", 30)
        if self.game is not None:
            self._fly_coins((sx, sy), self._panel_pos(self.game.current), gold)

    def key(self, k: int) -> None:
        if getattr(self, "_loading", None):
            return
        ph = self.phase
        if k == Qt.Key_M:
            self._toggle_map()
            return
        if k == Qt.Key_L:
            self._toggle_night()
            return
        if ph == "choose":
            if k in (Qt.Key_1, Qt.Key_Left):
                self._choose_path(0)
            elif k in (Qt.Key_2, Qt.Key_Right):
                self._choose_path(1)
            return
        if ph == "setup" and Qt.Key_1 <= k <= Qt.Key_4:
            self._setup(k - Qt.Key_1 + 1)
        elif ph == "pick" and Qt.Key_1 <= k <= Qt.Key_4:
            self._pick_character(k - Qt.Key_1)
        elif ph == "await_roll":
            if k in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
                self._roll()
            elif k in (Qt.Key_Up, Qt.Key_Down, Qt.Key_D, Qt.Key_Tab):
                kinds = [kind for kind, _r in self._tray_rects()]
                i = kinds.index(self.die_choice) if self.die_choice in kinds else 0
                self._pick_die(kinds[(i + (1 if k != Qt.Key_Up else -1)) % len(kinds)])
        elif ph == "steer" and Qt.Key_1 <= k <= Qt.Key_6:
            self._throw("steer", k - Qt.Key_1 + 1)
        elif ph in ("word", "chest", "brig"):
            handler = {"word": self._answer_word, "chest": self._answer_chest, "brig": self._answer_brig}[ph]
            if k in YES_KEYS:
                handler(True)
            elif k in NO_KEYS:
                handler(False)
        elif ph == "map":
            challenge = self.card[0].kind == "challenge"
            if k in YES_KEYS or (not challenge and k == Qt.Key_Space):
                self._answer_map(True)
            elif challenge and k in NO_KEYS:
                self._answer_map(False)
        elif ph == "prize" and k in YES_KEYS + (Qt.Key_Space,):
            self._close_prize()
        elif ph == "game_intro" and k in YES_KEYS + (Qt.Key_Space,):
            self._start_mini()

    # -- per-frame update ---------------------------------------------------
    def tick(self, dt: float) -> None:
        self.phase_t += dt
        if self.map_view and self.phase not in self.MAP_PHASES:
            self.map_view = False
        g = self.game
        if g is not None:
            for i, pl in enumerate(g.players):
                self.coin_shown[i] += (pl.gold - self.coin_shown[i]) * min(1.0, dt * 6)
        self._tick_camera(dt)
        self._tick_flights(dt)
        ph = self.phase
        if ph == "rolling":
            self._tick_dice()
        elif ph == "moving":
            m = self.moving
            if m["to"] is None:  # starting a hop: which square next? (at a fork, the player chooses)
                if m["dir"] > 0:
                    options = g.next_squares()
                    if len(options) > 1:
                        self._ask_path(options)
                        return
                    m["to"] = options[0]
                else:
                    m["to"] = g.prev_square()
            m["t"] += dt
            if m["t"] >= m["hop_t"]:
                m["t"] = 0.0
                earned = g.step_to(m["to"], forward=m["dir"] > 0)
                m["to"] = None
                self._hop_sound(m)
                if earned:
                    self._gold_fx(SET_SAIL, earned)
                    self._say(f"{g.player.name} sails past SET SAIL: +{earned} gold!", "#1f6fb8")
                m["left"] -= 1
                if m["left"] <= 0:
                    self.moving = None
                    m["then"]()
        elif ph == "flying":
            f = self.flying
            f["t"] += dt
            if f["t"] >= f["dur"]:
                self.flying = None
                sound.play("splash" if f["to"] == BRIG else "pop")
                then, self.fly_then = self.fly_then, None
                if then:
                    then()
                else:
                    self._after(0.6)
        elif ph == "flyover" and self.phase_t >= 3.4:
            self._start_turn()
        elif ph == "kraken" and self.phase_t >= 1.5:
            self._kraken_strikes()
        elif ph == "event" and self.phase_t >= self.wait:
            then, self.next_step = self.next_step, None
            then()
        elif ph == "after" and self.phase_t >= self.wait:
            self._end_turn()

    def _hop_sound(self, m: dict) -> None:
        ch = self.game.player.character
        if ch == "parrot":
            sound.play("squawk" if m["left"] == 1 else "flip")
        elif ch == "crab":
            sound.play("click")
        elif ch == "monkey":
            sound.play("pop")
        else:
            sound.play("flip")

    def _draw_title(self, p: QPainter, cx: float, cy: float) -> None:
        words = (("PIRATE", "#ff5d5d"), ("-OPOLY", "#ffcc33"))
        widths = [self._tpath(wd, 34)[1] for wd, _c in words]
        x = cx - sum(widths) / 2
        for (wd, col), w in zip(words, widths):
            path, _w = self._tpath(wd, 34)
            p.save()
            p.translate(x + w / 2, cy)
            p.setPen(QPen(INK, 9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
            p.setPen(QPen(WHITE, 3.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPath(path)
            p.setPen(Qt.NoPen)
            p.setBrush(qc(col))
            p.drawPath(path)
            p.restore()
            x += w

    def _icon_game(self, p: QPainter, r: QRectF) -> None:
        cx, cy = r.center().x(), r.center().y() - 8
        pad = QRectF(cx - 34, cy - 18, 68, 38)
        rounded(p, pad, 17, "#7c3aed", INK, 2.5)
        p.fillRect(QRectF(cx - 23, cy - 3, 16, 6), WHITE)
        p.fillRect(QRectF(cx - 18, cy - 8, 6, 16), WHITE)
        circle(p, cx + 14, cy - 4, 5, "#ffd43b", INK, 1.5)
        circle(p, cx + 24, cy + 4, 5, "#ff5d5d", INK, 1.5)
        star(p, cx + 30, cy - 22, 9, "#ffd43b", INK, 1.5)
        self._label(p, "GAME!", cx, r.bottom() - 18, 18, "#6d28d9")

    def _icon_chest(self, p: QPainter, r: QRectF) -> None:
        cx, cy = r.center().x(), r.center().y() - 4
        rounded(p, QRectF(cx - 28, cy - 4, 56, 32), 5, "#a0612d", INK, 2.5)
        lid = QPainterPath(QPointF(cx - 30, cy - 2))
        lid.cubicTo(QPointF(cx - 30, cy - 28), QPointF(cx + 30, cy - 28), QPointF(cx + 30, cy - 2))
        lid.closeSubpath()
        p.setPen(QPen(INK, 2.5))
        p.setBrush(QColor("#c07a3a"))
        p.drawPath(lid)
        for dx in (-17, 17):
            p.fillRect(QRectF(cx + dx - 3, cy - 21, 6, 48), QColor("#ffcc33"))
        rounded(p, QRectF(cx - 7, cy - 4, 14, 13), 3, "#ffcc33", INK, 2)
        self._label(p, "?", cx, cy - 32, 22, "#c2410c")
        self._label(p, "CHEST", cx, r.bottom() - 16, 17, "#8a5a2b")

    def _draw_corner(self, p: QPainter, kind: str, r: QRectF) -> None:
        cx, cy = r.center().x(), r.center().y()
        if kind == "start":
            super()._draw_corner(p, kind, r)
            p.save()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#c9f2ff"))
            p.drawRect(QRectF(cx + 2, r.bottom() - 40, 40, 30))
            p.restore()
            self._label(p, f"+{SALARY}", cx + 16, r.bottom() - 26, 20, INK)
        elif kind == "bay":
            super()._draw_corner(p, "treasure", r)
            p.fillRect(QRectF(r.left() + 4, r.top() + 6, r.width() - 8, 32), QColor("#ffe7a3"))
            p.fillRect(QRectF(r.left() + 4, r.bottom() - 34, r.width() - 8, 30), QColor("#ffe7a3"))
            self._label(p, "TREASURE BAY", cx, r.top() + 22, 15, "#c2410c")
            self._label(p, "Win the pot!", cx, r.bottom() - 18, 16, INK)
        elif kind == "brig":
            self._label(p, "THE BRIG", cx, r.top() + 22, 19, "#3a3550")
            cell = QRectF(cx - 36, cy - 22, 72, 52)
            rounded(p, cell, 6, "#4b4560", INK, 3)
            circle(p, cx, cy + 6, 14, "#ffe2c6", INK, 2)
            circle(p, cx - 5, cy + 3, 2.5, INK)
            circle(p, cx + 5, cy + 3, 2.5, INK)
            p.setPen(QPen(QColor("#9ca3af"), 5, Qt.SolidLine, Qt.RoundCap))
            for j in range(5):
                x = cell.left() + 8 + j * 14
                p.drawLine(QPointF(x, cell.top() + 3), QPointF(x, cell.bottom() - 3))
            self._label(p, "Just visiting", cx, r.bottom() - 17, 15, INK)
        elif kind == "kraken":
            self._label(p, "KRAKEN!", cx, r.top() + 22, 20, "#6d28d9")
            for j, dx in enumerate((-30, -10, 12, 32)):
                path = QPainterPath(QPointF(cx + dx, cy + 30))
                path.cubicTo(QPointF(cx + dx - 14, cy + 10), QPointF(cx + dx + 14, cy - 2), QPointF(cx + dx + (6 if j % 2 else -6), cy - 18))
                p.setPen(QPen(INK, 12, Qt.SolidLine, Qt.RoundCap))
                p.setBrush(Qt.NoBrush)
                p.drawPath(path)
                p.setPen(QPen(QColor("#9b5de5"), 7, Qt.SolidLine, Qt.RoundCap))
                p.drawPath(path)
            self._label(p, "To the brig!", cx, r.bottom() - 17, 15, INK)

    def _hud_t(self) -> float:
        """The clock for the panels' little idle animations, ticking 10 times a second: they still
        bob and wave, but the 2D layer only needs redrawing 10 times a second while nothing else moves."""
        return math.floor(self.t * 10) / 10

    def _draw_panels(self, p: QPainter) -> None:
        g = self.game
        for i, pl in enumerate(g.players):
            r = QRectF(14, 76 + i * 92, 214, 82)
            active = i == g.current and self.state == "play" and self.phase != "over"
            col = qc(pl.color)
            if active:
                r.translate(0, -abs(3 * math.sin(self._hud_t() * 4)))
                rounded(p, r.adjusted(-5, -5, 5, 5), 26, QColor(col.red(), col.green(), col.blue(), 90))
            rounded(p, r, 22, QColor(255, 255, 255, 238), col if active else INK, 4 if active else 3)
            circle(p, r.left() + 32, r.top() + 41, 25, col.lighter(160), INK, 2.5)
            p.save()
            p.translate(r.left() + 32, r.top() + 64)
            draw_character(p, pl.character, 52, col, self._hud_t() + i)
            p.restore()
            self._left_label(p, pl.name, r.left() + 64, r.top() + 18, 16, 140)
            _coin(p, r.left() + 74, r.top() + 42, 10)
            self._left_label(p, str(round(self.coin_shown[i])), r.left() + 89, r.top() + 42, 18)
            flag_x = r.left() + 136
            p.setPen(QPen(INK, 2))
            p.drawLine(QPointF(flag_x, r.top() + 51), QPointF(flag_x, r.top() + 31))
            poly(p, [QPointF(flag_x, r.top() + 31), QPointF(flag_x + 13, r.top() + 35), QPointF(flag_x, r.top() + 40)], col, INK, 1.5)
            self._left_label(p, str(len(g.owned(i))), flag_x + 9, r.top() + 44, 17)
            x = r.left() + 66
            for kind in SPECIAL_DICE:
                n = pl.dice.get(kind, 0)
                if n:
                    draw_die_icon(p, x + 8, r.top() + 66, 15, kind, 6 if kind != "snail" else 3)
                    if n > 1:
                        self._left_label(p, f"x{n}", x + 17, r.top() + 67, 12)
                        x += 14
                    x += 22
            if pl.shields:
                draw_shield_icon(p, x + 8, r.top() + 64, 17)
                if pl.shields > 1:
                    self._left_label(p, f"x{pl.shields}", x + 18, r.top() + 67, 12)
            if pl.in_brig:
                rounded(p, QRectF(r.right() - 52, r.top() + 54, 46, 20), 8, "#4b4560", INK, 1.5)
                text(p, "BRIG", r.right() - 29, r.top() + 64, 11, WHITE)

    def _draw_tray(self, p: QPainter) -> None:
        pl = self.game.player
        for kind, r in self._tray_rects():
            sel = kind == self.die_choice
            rr = r.translated(0, -6 if sel else 0)
            if sel:
                rounded(p, rr.adjusted(-5, -5, 5, 5), 20, QColor(255, 214, 10, 150))
            rounded(p, rr, 16, QColor(255, 255, 255, 240), "#ff7a1a" if sel else INK, 4 if sel else 2.5)
            bob = math.sin(self._hud_t() * 4 + r.x()) * 2 if sel else 0
            draw_die_icon(p, rr.left() + 27, rr.center().y() + bob, 32, kind, {"snail": 3, "golden": 6, "steer": 4}.get(kind, 5))
            text(p, DICE[kind].name, rr.left() + 72, rr.top() + 22, 14, INK, max_w=60)
            n = "∞" if kind == "normal" else f"x{pl.dice.get(kind, 0)}"
            text(p, n, rr.left() + 72, rr.top() + 44, 16 if kind != "normal" else 20, "#c2410c")
            text(p, DICE[kind].blurb, rr.center().x(), rr.bottom() - 9, 10, "#6b5ca5", bold=False, max_w=rr.width() - 8)

    def _draw_flights(self, p: QPainter) -> None:
        for f in self.flights:
            if f["t"] < 0:
                continue
            u = min(1.0, f["t"] / f["dur"])
            e = ease_in_out(u)
            (ax, ay), (bx, by) = f["a"], f["b"]
            x = lerp(ax, bx, e)
            y = lerp(ay, by, e) - math.sin(math.pi * u) * f["arc"]
            _coin(p, x, y, 11 + 3 * math.sin(math.pi * u))

    def _draw_banner(self, p: QPainter) -> None:
        if self.phase in CARD_PHASES or self.phase == "minigame":
            return
        super()._draw_banner(p)

    def _draw_word_card(self, p: QPainter) -> None:
        sq = self.word_square
        g = self.game
        pl = g.player
        p.save()
        r = self._card_frame(p, f"{pl.name}, read it out loud!" if len(g.players) > 1 else "Read it out loud!",
                             GROUP_COLORS[sq.group])
        text(p, sq.word, 0, 4, 76, INK, max_w=r.width() - 50)
        if sq.owner is None:
            price = g.price(sq)
            if pl.gold + READ_BONUS >= price:
                hint = f"Read it right to BUY it for {price} gold!"
            else:
                hint = f"Read it for {READ_BONUS} gold (it costs {price} to buy)"
        elif sq.owner == g.current:
            if sq.level < MAX_LEVEL:
                hint = f"Your {LEVEL_NAMES[sq.level]}! Read it to build a {LEVEL_NAMES[sq.level + 1]} ({g.upgrade_cost(sq)} gold)"
            else:
                hint = f"Your castle! Read it for {READ_BONUS} gold."
        else:
            rent = g.rent(sq)
            owner = g.players[sq.owner]
            hint = f"{owner.name}'s {LEVEL_NAMES[sq.level]}: rent {rent} - read it to pay {(rent + 1) // 2}!"
        text(p, hint, 0, r.bottom() - 58, 17, "#6b5ca5", max_w=r.width() - 36)
        self._card_coins(p, r, pl.gold)
        p.restore()

    def _card_coins(self, p: QPainter, r: QRectF, gold: int) -> None:
        _coin(p, r.left() + 38, r.bottom() - 24, 11)
        text(p, f"You have {gold} gold", r.left() + 56, r.bottom() - 24, 15, "#8a5a2b", align="left")

    def _draw_map_card(self, p: QPainter) -> None:
        card, word = self.card
        p.save()
        r = self._card_frame(p, "TREASURE MAP", "#c2410c")
        if card.kind == "challenge":
            text(p, card.text, 0, -48, 21, INK, max_w=r.width() - 40)
            text(p, word, 0, 22, 64, "#1f6fb8", max_w=r.width() - 60)
            text(p, f"Do it for {card.gold} gold!", 0, r.bottom() - 32, 17, "#6b5ca5")
        else:
            text(p, card.text, 0, -30, 23, INK, max_w=r.width() - 40)
            if card.kind == "die":
                draw_die_icon(p, 0, 50, 64, card.die, 6)
            elif card.kind == "shield":
                draw_shield_icon(p, 0, 50, 70)
            elif card.kind in ("gold", "tax", "party"):
                n = card.gold
                for j in range(n):
                    _coin(p, (j - (n - 1) / 2) * 46, 52, 19)
            else:
                star(p, 0, 52, 28, GOLD, INK, 3)
        p.restore()

    def _draw_chest_card(self, p: QPainter) -> None:
        p.save()
        kind = getattr(self, "read_kind", "chest")
        title, col, ask, hint = {
            "chest": ("TREASURE CHEST!", "#b45309", "Read it to open the chest:", "Magic dice, shells or gold inside!"),
            "star": ("STAR SQUARE!", "#e0a100", f"Read it for {STAR_GOLD} gold:", "Shortcut squares pay out for reading!"),
            "fountain": ("WISHING FOUNTAIN", "#1f6fb8", "Read it for a magic die:", "Make a wish and read it out loud!"),
        }[kind]
        r = self._card_frame(p, title, col)
        text(p, ask, 0, -48, 21, INK, max_w=r.width() - 40)
        text(p, self.word, 0, 22, 66, col, max_w=r.width() - 60)
        text(p, hint, 0, r.bottom() - 32, 17, "#6b5ca5", max_w=r.width() - 30)
        p.restore()

    def _draw_brig_card(self, p: QPainter) -> None:
        p.save()
        r = self._card_frame(p, "THE BRIG", "#4b4560")
        text(p, f"{self.game.player.name}, read it to escape!", 0, -48, 21, INK, max_w=r.width() - 40)
        text(p, self.word, 0, 22, 66, "#3a3550", max_w=r.width() - 60)
        text(p, "Got it? Pick the lock and roll!", 0, r.bottom() - 32, 17, "#6b5ca5")
        p.restore()

    def _draw_prize_card(self, p: QPainter) -> None:
        pr = self.prize
        p.save()
        r = self._card_frame(p, pr["title"], "#e0a100")
        for j in range(8):
            a = self.t * 0.8 + j * math.pi / 4
            star(p, math.cos(a) * 150, 20 + math.sin(a) * 70, 9, "#ffd43b", None, 0)
        items = []
        if pr["die"]:
            items.append(("die", f"{DICE[pr['die']].name} die!", DICE[pr["die"]].blurb))
        if pr["shield"]:
            items.append(("shield", "Magic shell!", "stops rent or the Kraken once"))
        if pr["gold"]:
            items.append(("gold", f"+{pr['gold']} gold!", ""))
        if not items:
            items.append(("gold", pr["note"] or "Well played!", ""))
        elif pr["note"]:
            text(p, pr["note"], 0, r.bottom() - 30, 19, "#c2410c")
        for j, (kind, label, sub) in enumerate(items):
            y = -10 + j * 90 - (len(items) - 1) * 45
            k = ease_out_back(min(1.0, max(0.0, self.phase_t * 3 - j * 0.4)))
            p.save()
            p.translate(-110, y)
            p.scale(k, k)
            if kind == "die":
                draw_die_icon(p, 0, 0, 70, pr["die"], 6 if pr["die"] != "snail" else 3)
            elif kind == "shield":
                draw_shield_icon(p, 0, 0, 74)
            else:
                _coin(p, 0, 0, 30)
            p.restore()
            text(p, label, 40, y - (10 if sub else 0), 30, INK, max_w=230)
            if sub:
                text(p, sub, 40, y + 24, 15, "#6b5ca5", bold=False, max_w=230)
        p.restore()

    def _draw_game_card(self, p: QPainter) -> None:
        p.save()
        r = self._card_frame(p, "MINI-GAME!", "#7c3aed")
        from .arcade import draw_game_icon

        k = ease_out_back(min(1.0, self.phase_t * 2.5))
        p.save()
        p.translate(0, -10)
        p.scale(k, k)
        draw_game_icon(p, self.mini_key, 0, 0, 120, self.t)
        p.restore()
        text(p, quick_game_title(self.mini_key), 0, 78, 32, "#6d28d9", INK, 4, max_w=r.width() - 40)
        text(p, "A quick game with your words - win gold and dice!", 0, r.bottom() - 24, 15, "#6b5ca5",
             max_w=r.width() - 30)
        p.restore()

    def _draw_pick(self, p: QPainter) -> None:
        """The character select screen: each player in turn picks a pirate."""
        who = len(self.picks)
        col = QColor(PLAYER_COLORS[who])
        p.fillRect(QRectF(-2000, -2000, 5000, 5000), QColor(20, 15, 40, 90))
        card = QRectF(W / 2 - 330, 150, 660, 380)
        rounded(p, card, 34, WHITE, INK, 5, shadow=10)
        name = self._pick_names()[who]
        text(p, f"{name}, choose your pirate!", W / 2, 204, 30, col, INK, 6, max_w=600)
        for i, r in enumerate(self._pick_rects()):
            kind = CHARACTERS[i]
            taken = kind in self.picks
            owner = self.picks.index(kind) if taken else who
            rr = r if taken else r.translated(0, math.sin(self.t * 3 + i) * 4)
            face = QColor(PLAYER_COLORS[owner])
            rounded(p, rr, 24, face.lighter(175) if not taken else QColor("#d9d6e2"), INK if not taken else "#9b97ad", 4)
            p.save()
            p.translate(rr.center().x(), rr.top() + 160)
            draw_character(p, kind, 128, face, self.t * (0 if taken else 1) + i, moving=not taken)
            p.restore()
            text(p, CHARACTER_NAMES[kind], rr.center().x(), rr.bottom() - 30, 15, INK if not taken else "#7d7891", max_w=rr.width() - 12)
            if taken:
                tag = QRectF(rr.left() + 10, rr.top() + 10, rr.width() - 20, 30)
                rounded(p, tag, 15, face, INK, 2)
                text(p, self._pick_names()[owner], tag.center().x(), tag.center().y(), 13, WHITE, INK, 3, max_w=tag.width() - 10)
            else:
                circle(p, rr.left() + 22, rr.top() + 22, 15, WHITE, INK, 2)
                text(p, str(i + 1), rr.left() + 22, rr.top() + 22, 15, INK)
        hint = "Click a pirate, or press 1-4." if who == 0 else f"{who} picked - {self.pick_n - who} to go!"
        text(p, hint, W / 2, 500, 16, "#6b5ca5", bold=False, max_w=600)

    def _draw_setup(self, p: QPainter) -> None:
        p.fillRect(QRectF(-2000, -2000, 5000, 5000), QColor(20, 15, 40, 90))
        card = QRectF(W / 2 - 330, 170, 660, 340)
        rounded(p, card, 34, WHITE, INK, 5, shadow=10)
        text(p, "How many pirates are playing?", W / 2, 228, 30, "#c2410c", INK, 6, max_w=600)
        for i, r in enumerate(self._setup_rects()):
            rr = r.translated(0, math.sin(self.t * 3 + i) * 4)
            rounded(p, rr, 22, QColor(PLAYER_COLORS[i]).lighter(160), INK, 4)
            text(p, str(i + 1), rr.center().x(), rr.top() + 36, 38, WHITE, INK, 7)
            n = i + 1
            for j in range(n):
                cx = rr.center().x() + (j - (n - 1) / 2) * (30 if n > 2 else 44)
                p.save()
                p.translate(cx, rr.bottom() - 22)
                draw_character(p, CHARACTERS[j], 62 if n <= 2 else 46, PLAYER_COLORS[j], self.t + j)
                p.restore()
        text(p, "Captain, Polly Parrot, Crabby and Cheeky Monkey are ready to sail!", W / 2, 488, 16, "#6b5ca5",
             bold=False, max_w=600)
