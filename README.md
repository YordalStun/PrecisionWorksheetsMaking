# Precision Worksheet Maker

A small local desktop app for creating **Precision Teaching** practice
materials from the same 5 target words: a probe sheet for fluency
practice, plus seven printable games/sheets. Enter a child's first name and
5 words once, and generate any of the eight as a printable **PDF** and/or
**Word (.docx)** file, ready to print in bulk.

## The eight activities

### Probe sheets

The "see it, say it" fluency practice grid, inspired by the layout of
[Worksheet Genius's Precision Teaching
generator](https://worksheetgenius.com/design/precision-worksheet/). Each
page has:

- A header with the child's name, the date, and the sheet number
- (Optional) the list of the 5 target words for reference
- A grid of big, roomy cells (5 columns x 4 rows by default, adjustable)
  filled with the 5 words, repeated evenly and shuffled so no two
  neighbouring cells hold the same word - each sheet in a batch is
  shuffled differently, so re-using the pack doesn't let a child memorise
  the order
- Rows padded to stretch down and fill the page, with the word text sized
  as large as it can be without needing to wrap - if a word is still too
  wide for its box (a long word, or a grid with lots of columns), that
  sheet's font shrinks just enough to fit rather than spilling over the
  lines
- Row numbers down the left edge, so you can count how far the child got
- (Optional, on by default) a compact **Progress Tracker** table along the
  bottom of the sheet - three rows (Try, Date, Score) by 10 columns, one
  per try, left entirely blank for you to fill in by hand, so the same
  sheet's results can be logged across as many days/tries as you like
  without any dates being guessed or pre-filled. The grid above it is
  sized a little shorter to make room. Turn it off with the checkbox on
  the Probe Sheets tab if you'd rather the grid used the full page.

### Matching pairs game

A sheet of big cut-out cards - each of the 5 words appears on exactly two
cards, filling as much of the page as it can. Cut them out, shuffle,
lay them face down, and take turns flipping two at a time looking for a
match - say the word out loud as you flip it.

### Snakes & Ladders

A full, colourful 100-square board (pastel rainbow rows, chunky striped
snakes with faces) with ladders to climb and snakes to slide down, plus a
handful of word squares showing one of the target words instead of a
number - land on one and read it out loud for a bonus roll. Every board
is randomly different, but always follows a few rules so it makes sense
at a glance: ladders and snakes span 1-4 rows and are mostly upright
(never a long sideways slide), none of them cross or touch each other,
and no snake or ladder ever passes over a word square. Needs a die and a
counter per player, which the app doesn't provide.

### Adventure Boards

Colourful roll-and-read board games in four themes:

- **Treasure Island** - stepping stones across a sandy island in the sea;
  gold coins (roll again) and grabby crabs (back 2); X marks the spot.
- **Space Race** - hop from planet to planet; rocket boosts (forward 2)
  and black holes (back 2); finish on the Moon.
- **Rainbow Swirl** - a spiral track winding into a golden star;
  rainbows (roll again) and rain clouds (back 2).
- **Froggy Pond** - lily pads across a pond; dragonflies (forward 2) and
  splashes (back 2).

Each board is a winding path of word spaces from START to FINISH with a
few bonus/oops spaces, a "Player" name banner, the word list as coloured
chips, and a picture-based How to play box. Every board is randomly
different - the shape of the path (start corner, wiggles, number of
rows/turns, number of spaces), the word order, where the special spaces
fall and where the decorations go. Special spaces are always at least 3
apart, so "forward 2"/"back 2" always lands on an ordinary word space.
Pick one theme, a mix of all four, or "surprise me", and how many boards
to print (each on its own page of one PDF/Word file). Any words work -
long words just get a smaller font to fit their space.

### Bingo

Each card is a shuffled 4x4 grid of the 5 words (so every word appears a
few times per card, in a different arrangement on every card). Call out
words one at a time - from the same 5-word list - and cross off every
matching cell; first to complete a full line, across, down, or diagonal,
shouts BINGO! Generates as many cards as you ask for, one per page.

### Word Search

The 5 words hidden in a grid of letters, reading across, down, or
diagonally down-right (no backwards or upside-down words, to keep it
approachable for early readers). The grid grows automatically to fit
longer words. A quieter, independent activity - find and circle each
word, then check it off the list underneath.

### Word Trail

A winding, boustrophedon path of 27 rainbow-coloured word circles from a
green **Start** to a gold **Finish**, connected by a hand-drawn, wiggly (rather than
straight) trail - the same 5 words repeated, shuffled, and evenly
distributed along it. Needs a die and a counter per player: take turns
rolling and moving that many circles along the trail, reading each word
out loud as you land on it. Available as A4, or an A3 "bigger" variant
(same 27 circles, just larger) - pick the paper size on its tab.

### Large Print Words

Each of the 5 words shown alone, as big as possible, one per landscape
page - nothing else on the page. Handy for holding a word up at a
distance, or for a child who benefits from bigger print than a shared
grid/board can offer.

Everything is set in **Comic Sans MS** (see the Fonts section below) for
a friendly, easy-to-read look.

## Word Arcade (on-screen games)

Each child's page has a big **Play games!** button (and a **Games** tab
showing the game tiles) that opens the **Word Arcade** - a bright,
full-window hub of game tiles using that week's words automatically. Click
a tile to play; every game has a "Ready? 3, 2, 1, GO!" start, animated
characters, sound effects (tiny synthesized blips - no audio files), a
results card with 1-3 stars and a "New best score!" line, and Play again /
Arcade buttons. Esc goes back to the hub. Scores are saved per child, shown
on the tiles (best score + stars), in the History tab's **Games played**
list, and in the Excel export.

- **Pirate-opoly** *(new, full 3D city)* - the big version: a Monopoly-
  style game for 1-4 players whose board is a busy 3D city (streets, cars,
  buses, people, a harbour with pirate ships, the Kraken and a volcano
  island). The camera follows your pawn at street level - Captain, Polly
  Parrot, Crabby or Cheeky Monkey, each moving their own way - and rises to
  a bird's-eye view of the whole board at the start of each round. Start
  with 20 gold; read a word to BUY its square, then build a house, a hotel
  and a castle (with a crown) there. Land on another pirate's square and
  pay them rent - reading the word halves it; a full colour set doubles
  it. Collect magic dice (golden 4-6, double, steering, snail 1-3) and
  magic shells, open treasure chests, play quick 25-second versions of the
  arcade games on the GAME squares for gold and dice, dodge the Kraken
  (straight to the brig - read a word to escape) and scoop the pot at
  Treasure Bay. Richest pirate wins (about 10 minutes) - and building pays:
  at the end streets and their buildings count for half again what they
  cost, the top builder gets +10 gold and every full colour set +5. After
  choosing how many are playing, each player picks their pirate on a
  character select screen (click or press 1-4).
  Like Mario Party, two forks lead off the board onto shortcuts through the
  town square: star squares (read a word for 2 gold), chests, maps and a
  wishing fountain (read a word for a magic die) - pick a way with the
  arrows. Cards, chests and the new squares always use the word practised
  least so far, mini-games use the least practised words first, and the end
  screen says how many of the child's words came up. Every mini-game is
  capped at about 40 seconds. **Map** (or M) shows the whole board from
  above with every player marked and a words-practised chart; **Night** (or
  L) switches to night time with lit windows, street lamps and headlights.
  The sun follows the camera and a soft light follows the player whose
  turn it is. It needs the computer's graphics card and starts in about a
  second (a "Building the city..." card shows at once, and a click or key
  skips the 3-2-1 countdown). Below about 27 frames a second it steps down by itself - first no
  shadows or anti-aliasing ("fast"), then the 3D drawn at 80% and 65% size
  ("fast+", "fast++"); the FPS counter shows how it's doing.
- **Pirate Island** *(3D)* - a Monopoly-style board game for 1-4
  players on a 3D island in the sea. Roll the tumbling die and hop your
  pirate pawn round the island; land on a word and read it out loud (a
  grown-up taps *Got it!*) to earn a gold coin and build a hut in your
  colour there. Land on your own hut to grow it into a sandcastle; land on
  someone else's and they get a coin of rent. Owning both squares of a
  colour set pays a bonus. Corners: SET SAIL (+1 coin each lap), Treasure
  (+2), Cannon (zoom 4) and Quicksand (back 3); treasure-map squares deal
  surprise cards. Most coins after the last round wins (about 5 minutes).
- **Rocket Blitz** - read the word on the rocket; a grown-up taps
  *Read it!* (or presses →) to blast it off. 60 seconds, with streaks.
- **Bubble Pop** - Finn the fish asks for a word; pop the bubble with
  that word in it. 8 rounds.
- **Whack-a-Word** *(new)* - moles pop up holding words; bonk only the
  ones showing the target word. 45 seconds.
- **Word Catcher** *(new)* - move the basket to catch only the apples
  with the target word. 45 seconds.
- **Memory Match** - flip cards to find the pairs, saying each word.
- **Peekaboo Owl** - Hoot shows a word, then hides it behind his wings;
  say it, then *Peek!* to check.
- **Letter Train** - pop letter balloons in order to load the word onto
  the train (faint letters show what goes where), say it, and wave it off.
- **Surprise me!** picks one at random.

The games are drawn with QPainter (Pirate-opoly's city with Qt Quick 3D) in `precision_worksheets/arcade/`
(`engine.py` = shared game loop and effects, `games.py` = the games,
`pirate_island.py` = the 3D board game and its small perspective camera,
`pirate_opoly.py` = Pirate-opoly's rules and screens, `opoly_city.py` = its
3D city, drawn on the graphics card with Qt Quick 3D, `opoly_shapes.py` = its shapes
and instance tables (crowds and traffic are moved in numpy each frame), `opoly_bake.py` =
merges the still scenery into a few meshes,
`arcade.py` = hub and window, `sound.py` = sound effects) and scale to fill
whatever size the window is. Scores from before the arcade redesign still
count (the original five games kept their keys).

## Requirements

- Windows 10/11
- [Python 3.10+](https://python.org) if running from source or building
  the `.exe` yourself (tick **"Add python.exe to PATH"** during install).
  Not needed once you have a built `.exe`.

## Quick start (run from source)

```
pip install -r requirements.txt
python run.py
```

This opens the app window. Tkinter (the GUI toolkit used here) ships with
the standard Windows Python installer, so no extra GUI packages are needed.

## Building a standalone Windows .exe

Cross-building a Windows executable isn't possible from this Linux
sandbox, so this step needs to be run once **on your own Windows PC**:

1. Copy this project folder onto your Windows machine (or `git clone` it).
2. Double-click `build_windows_exe.bat`.
3. It installs the required packages plus [PyInstaller](https://pyinstaller.org)
   and builds `dist\PrecisionWorksheetMaker.exe`.
4. Copy that `.exe` anywhere you like (e.g. the Desktop) - it runs without
   Python installed from then on.

## How to use it

1. Open the app.
2. Enter the child's first name, the 5 words, and tick PDF and/or Word.
3. Either:
   - Click **Generate ALL sheets** (just below the name/words section) to
     create all eight activities in one go, all on A4 paper, using each
     tab's current settings (e.g. number of probe sheets or bingo cards) -
     or
   - Pick a tab - **Probe Sheets**, **Matching Pairs Game**, **Snakes &
     Ladders**, **Bingo**, **Word Search**, **Word Trail**, **Adventure
     Boards**, or **Large Print Words** - adjust that activity's options if you want, and click
     its own Generate button.
4. Choose (or accept the default) output folder - it defaults to
   `Documents\PrecisionWorksheets`.
5. The file(s) appear in that folder, ready to print. You can switch tabs
   and generate the other activities from the same name/words without
   re-entering them.

### Picking a child's words

For a tracked child, each week's practice words are picked automatically:
words they've tried but not mastered come first, then new words from near
the front of their word list (the next 15) in a random order, never two
look-alikes together (*the / they / then*, *said / sad*). **Shuffle unknown
words** picks a fresh random set from every word they don't know yet, and
**Shuffle known words** re-picks the known ones; **Choose words myself...**
lets you hand-pick. A shuffled or hand-picked set stays until a word is
mastered.

### Summary sheet for all children

On the **Children** screen, **Summary sheet - all children (PDF)...** prints
one landscape sheet with a row per child: year group, word list, known at
first assessment, known now, learned through practice, words practised and
practice sessions (the Summary box of each child's progress report), with
class totals at the bottom. It runs on to more pages if there are many
children, repeating the headings.

### Export all data

**Export all data...** on the Children screen saves everything the app
stores - each child's first name, year group, word list, known and learning
words (with times seen / correct), known-words tests, every practice session
word by word, and game scores - as one JSON file, e.g. to give to an AI
assistant to help organise groups and next steps.

### Import archive

**Import archive...** on the Children screen reads a precision teaching
archive (`Precision_teaching_archive_*.zip`, or the
`ai/precision_teaching_data.json` inside it) and only ADDS to the app:
children already here keep their known words, tests and sessions exactly as
they are, and their paper and spreadsheet sessions are added to their
history (marked "[archive]"; sessions the archive copied from the app are
skipped). Children not in the app yet are added on their word list, with
their Year 3/4 checklist as the first test and the archive's known words
now. A child with paper sheets only goes on First 100 with the words they
read 20/20. A backup copy of the database is saved first, and importing the
same archive again adds nothing twice.

## Fonts

Every page is set in **Comic Sans MS**. It's a standard Windows font (has
shipped with every edition of Windows since 3.1), so:

- **Word (.docx) files** just reference it by name - Word uses whatever
  copy is already installed on the PC that opens the file, which on
  Windows is always the real thing.
- **PDF files**, and any image-based page (the Snakes & Ladders board, the
  Word Trail, Large Print Words), need an actual font *file* at the point
  they're built. The app looks for the real `C:\Windows\Fonts\comic.ttf`
  (and `comicbd.ttf` for bold) on the machine it's running on and uses
  those. We don't bundle Comic Sans MS in this repo ourselves - it's a
  Microsoft font and redistributing the file isn't allowed - but since
  it's already on essentially every Windows PC, the app finds it
  automatically. If it's ever missing: PDF text falls back to a plain
  built-in font, and image-based pages fall back to a bundled copy of
  [Comic Neue](https://github.com/crozynski/comicneue) (a free, open-licence
  Comic Sans lookalike - see `precision_worksheets/assets/fonts/OFL.txt`),
  rather than either one crashing (see `precision_worksheets/fonts.py`).

## Project layout

```
run.py                            entry point - launches the GUI
precision_worksheets/
  generator.py                     word-grid shuffling logic (no UI/file code)
  fonts.py                         finds Comic Sans MS, or the bundled fallback
  layout.py                        sizes the grid font to fill (not overflow) a box
  pdf_export.py                    probe sheets -> PDF (reportlab)
  docx_export.py                    probe sheets -> Word doc (python-docx)
  docx_helpers.py                  shared python-docx table helpers
  large_print.py                   large-print single-word pages -> PDF/Word
  gui.py                            the Tkinter window that ties it together
  arcade/                          the Word Arcade on-screen games (QPainter)
  games/
    _drawing.py                     shared Pillow drawing/export helpers for image-based pages
    _fun.py                         playful drawing kit: canvas, bouncy titles, word chips, little pictures, smooth paths
    adventure_boards.py             themed roll-and-read boards with random winding paths -> PDF/Word
    pairs_cards.py                  matching-pairs game -> PDF/Word
    snakes_and_ladders.py           board game (drawn with Pillow) -> PDF/Word
    bingo.py                         bingo cards -> PDF/Word
    word_search.py                   hidden-word puzzle -> PDF/Word
    word_trail.py                    winding word-circle trail (drawn with Pillow) -> PDF/Word
  assets/fonts/                    bundled Comic Neue fallback font + its licence
tests/                              unit tests for the above
build_windows_exe.bat               packages the app as a Windows .exe
```

`generator.py`'s word-grid shuffling is deliberately independent of any
one activity's PDF/Word/GUI code, so the matching-pairs and bingo grids
reuse it directly (each is literally the same function with a different
grid shape / word-repeat count) rather than duplicating the shuffling
rules.

## Running the tests

```
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

These cover the word-shuffling logic, every game's board/card/puzzle
generation (including that every Word Search word is actually findable
in its grid), and all exporters. The GUI itself was exercised end-to-end
in this sandbox using a virtual display (Xvfb) to drive the real Tkinter
widgets and confirm each tab's generate/validate flow doesn't crash and
produces correct files - but it hasn't been visually checked on an
actual Windows desktop yet, so it's worth a quick look once you have it
running there.

## Roadmap

More game ideas were floated (a spinner game, snap) but aren't built yet
- this covers probe sheets, matching pairs, Snakes & Ladders, bingo, word
search, word trail, and large print words.
