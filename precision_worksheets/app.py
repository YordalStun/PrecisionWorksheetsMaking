"""The main per-child word-tracking app (PySide6 / Qt edition).

A home screen listing every child, an "Add Child" wizard that seeds their
starting word list from an initial checklist, and a per-child screen that
generates sheets from whichever 5 words the tracking data says are due,
then lets you log a week's results back in. The original one-off,
type-your-own-5-words generator (precision_worksheets.quick_sheet) is
still reachable from the home screen for a quick sheet that doesn't need
a tracked child.
"""

from __future__ import annotations

import datetime
import os
import random
import re
import sqlite3
import subprocess
import sys

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import db
from .data.word_lists import TIERS, TIERS_BY_KEY
from .docx_export import export_docx
from .games.bingo import build_bingo_cards, export_bingo_docx, export_bingo_pdf
from .games.pairs_cards import build_pairs_card_sheet, export_pairs_cards_docx, export_pairs_cards_pdf
from .games.snakes_and_ladders import build_board as build_snakes_and_ladders_board
from .games.snakes_and_ladders import export_board_docx, export_board_pdf
from .games.word_search import build_word_search, export_word_search_docx, export_word_search_pdf
from .games.word_trail import build_word_trail, export_word_trail_docx, export_word_trail_pdf
from .games.adventure_boards import build_adventure_boards, export_adventure_docx, export_adventure_pdf
from .generator import build_probe_sheets
from .pdf_export import export_pdf
from .style import STYLESHEET

DEFAULT_OUTPUT_DIR = os.path.join(os.path.expanduser("~"), "Documents", "PrecisionWorksheets")
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*]')
CHECKLIST_COLUMNS = 5


def _safe_filename(name: str) -> str:
    cleaned = INVALID_FILENAME_CHARS.sub("_", name).strip().strip(".")
    return cleaned or "child"


def _open_folder(path: str) -> None:
    try:
        if sys.platform == "win32":
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.run(["open", path], check=False)
        else:
            subprocess.run(["xdg-open", path], check=False)
    except OSError:
        pass


# ----------------------------------------------------------------------
# Message-box helpers, kept as module-level functions so tests can patch
# them instead of fighting a real modal event loop.
# ----------------------------------------------------------------------
def show_error(parent: QWidget, title: str, text: str) -> None:
    QMessageBox.critical(parent, title, text)


def show_info(parent: QWidget, title: str, text: str) -> None:
    QMessageBox.information(parent, title, text)


def ask_yes_no(parent: QWidget, title: str, text: str) -> bool:
    answer = QMessageBox.question(parent, title, text, QMessageBox.Yes | QMessageBox.No)
    return answer == QMessageBox.Yes


def _hline() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    line.setFrameShadow(QFrame.Plain)
    return line


class MainWindow(QMainWindow):
    """Owns the window and swaps a single content widget between screens,
    so navigating around feels like one app rather than a pile of popups."""

    def __init__(self, db_path: str | None = None):
        super().__init__()
        self.setWindowTitle("Precision Worksheet Maker")
        self.resize(1050, 760)
        self.setMinimumSize(860, 620)
        self.setStyleSheet(STYLESHEET)

        self.conn = db.connect(db_path)

        host = QWidget()
        host.setObjectName("ContentHost")
        self._layout = QVBoxLayout(host)
        self._layout.setContentsMargins(20, 20, 20, 20)
        self.setCentralWidget(host)

        self.page: QWidget | None = None
        self.show_children_list()

    def _set_page(self, widget: QWidget) -> None:
        if self.page is not None:
            self._layout.removeWidget(self.page)
            self.page.setParent(None)
            self.page.deleteLater()
        self.page = widget
        self._layout.addWidget(widget)

    def show_children_list(self) -> None:
        self._set_page(
            ChildrenListScreen(
                self.conn,
                on_open_child=self.show_child,
                on_add_child=self.show_add_child,
                on_quick_sheet=self.open_quick_sheet,
                on_refresh=self.show_children_list,
            )
        )

    def show_add_child(self) -> None:
        self._set_page(AddChildScreen(self.conn, on_done=self.show_children_list, on_cancel=self.show_children_list))

    def show_child(self, child_id: int) -> None:
        self._set_page(ChildScreen(self.conn, child_id, on_back=self.show_children_list))

    def open_quick_sheet(self) -> None:
        from .quick_sheet import QuickSheetScreen

        self._set_page(QuickSheetScreen(on_back=self.show_children_list))


class ChildrenListScreen(QWidget):
    def __init__(self, conn, on_open_child, on_add_child, on_quick_sheet, on_refresh=None):
        super().__init__()
        self.on_refresh = on_refresh
        layout = QVBoxLayout(self)
        layout.setSpacing(16)

        header = QHBoxLayout()
        title = QLabel("Children")
        title.setObjectName("HeaderLabel")
        header.addWidget(title)
        header.addStretch(1)

        add_btn = QPushButton("+ Add Child")
        add_btn.setObjectName("AccentButton")
        add_btn.clicked.connect(on_add_child)
        header.addWidget(add_btn)

        quick_btn = QPushButton("Quick one-off sheet (no tracking)")
        quick_btn.clicked.connect(on_quick_sheet)
        header.addWidget(quick_btn)
        layout.addLayout(header)

        self.conn = conn
        import_btn = QPushButton("\u2b06 Import archive...")
        import_btn.setToolTip("Add records from a precision teaching archive (.zip or precision_teaching_data.json): "
                              "new children and paper/spreadsheet sessions. Nothing already here is changed.")
        import_btn.clicked.connect(self._import_archive)
        header.insertWidget(header.count() - 2, import_btn)
        children = db.list_children(conn)
        if children:
            summary_btn = QPushButton("\U0001f5a8 Summary sheet - all children (PDF)...")
            summary_btn.setToolTip("One sheet with every child's summary: known at first, known now, learned, "
                                   "words practised and practice sessions.")
            summary_btn.clicked.connect(self._export_class_summary)
            header.insertWidget(header.count() - 2, summary_btn)
            export_btn = QPushButton("\u2b07 Export all data...")
            export_btn.setToolTip("Save everything (children, words, results, games) as one file - e.g. to give to "
                                  "an AI assistant to help organise groups.")
            export_btn.clicked.connect(self._export_all_data)
            header.insertWidget(header.count() - 2, export_btn)
        if not children:
            empty = QLabel('No children yet - click "+ Add Child" to get started.')
            empty.setObjectName("MutedLabel")
            layout.addWidget(empty)
            layout.addStretch(1)
            return

        table = QTableWidget(len(children), 5)
        table.setHorizontalHeaderLabels(["Name", "Year group", "Current word list", "Progress", ""])
        table.verticalHeader().setVisible(False)
        table.verticalHeader().setDefaultSectionSize(44)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionMode(QTableWidget.NoSelection)
        table.setAlternatingRowColors(True)
        table.setShowGrid(False)
        table.horizontalHeader().setStretchLastSection(False)
        table.setColumnWidth(3, 230)
        table.setColumnWidth(4, 100)

        for r, child in enumerate(children):
            tier = TIERS_BY_KEY[child["current_tier"]]
            known = len(db.known_words(conn, child["id"], tier.key))
            total = len(tier.words)

            table.setItem(r, 0, QTableWidgetItem(child["name"]))
            table.setItem(r, 1, QTableWidgetItem(child["year_group"] or ""))
            table.setItem(r, 2, QTableWidgetItem(tier.label))
            table.setCellWidget(r, 3, _progress_cell(known, total))

            open_btn = QPushButton("Open")
            open_btn.clicked.connect(lambda _checked=False, cid=child["id"]: on_open_child(cid))
            cell = QWidget()
            cell_layout = QHBoxLayout(cell)
            cell_layout.setContentsMargins(4, 2, 4, 2)
            cell_layout.addWidget(open_btn)
            table.setCellWidget(r, 4, cell)

        header_view = table.horizontalHeader()
        header_view.setSectionResizeMode(0, header_view.ResizeMode.Stretch)
        header_view.setSectionResizeMode(1, header_view.ResizeMode.ResizeToContents)
        header_view.setSectionResizeMode(2, header_view.ResizeMode.Stretch)
        header_view.setSectionResizeMode(3, header_view.ResizeMode.Fixed)
        header_view.setSectionResizeMode(4, header_view.ResizeMode.Fixed)

        layout.addWidget(table, 1)


    def _export_class_summary(self) -> None:
        from .progress_report import export_class_summary

        default = os.path.join(DEFAULT_OUTPUT_DIR, f"progress_summary_{datetime.date.today():%Y-%m-%d}.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Save summary sheet", default, "PDF files (*.pdf)")
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            export_class_summary(self.conn, path)
        except OSError as exc:
            show_error(self, "Couldn't save the summary", str(exc))
            return
        if ask_yes_no(self, "Summary saved", "Summary sheet saved. Open the folder now?"):
            _open_folder(os.path.dirname(path) or os.getcwd())


    def _import_archive(self) -> None:
        from .archive_import import backup_database, load_archive, plan_import, run_import

        path, _ = QFileDialog.getOpenFileName(self, "Import precision teaching archive", DEFAULT_OUTPUT_DIR,
                                              "Archive (*.zip *.json)")
        if not path:
            return
        try:
            plan = plan_import(self.conn, load_archive(path))
        except (OSError, ValueError, KeyError) as exc:
            show_error(self, "Couldn't read the archive", str(exc))
            return
        if not plan.new_children and not plan.sessions:
            QMessageBox.information(self, "Nothing new", "Everything in this archive is already in the app.\n\n"
                                    + plan.describe())
            return
        if not ask_yes_no(self, "Import archive?",
                          plan.describe() + "\n\nNothing already in the app is changed or removed, and a backup "
                          "copy of the database is saved first. Import now?"):
            return
        try:
            backup = backup_database(self.conn)
            done = run_import(self.conn, plan)
        except (OSError, sqlite3.Error) as exc:
            show_error(self, "Couldn't import the archive", str(exc))
            return
        QMessageBox.information(
            self, "Archive imported",
            f"Added {len(done['children'])} children and {done['sessions']} sessions."
            + (f"\n\nBackup of the database before the import:\n{backup}" if backup else ""))
        if self.on_refresh is not None:
            self.on_refresh()

    def _export_all_data(self) -> None:
        from .data_export import export_all_json

        default = os.path.join(DEFAULT_OUTPUT_DIR, f"precision_worksheets_data_{datetime.date.today():%Y-%m-%d}.json")
        path, _ = QFileDialog.getSaveFileName(self, "Export all data", default, "JSON files (*.json)")
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            export_all_json(self.conn, path)
        except OSError as exc:
            show_error(self, "Couldn't export the data", str(exc))
            return
        if ask_yes_no(self, "Data exported",
                      "All the data is saved in one file - you can upload it to Claude to help organise.\n\n"
                      "Open the folder now?"):
            _open_folder(os.path.dirname(path) or os.getcwd())


def _progress_cell(known: int, total: int) -> QWidget:
    cell = QWidget()
    row = QHBoxLayout(cell)
    row.setContentsMargins(4, 2, 4, 2)
    row.setSpacing(8)

    bar = QProgressBar()
    bar.setRange(0, max(total, 1))
    bar.setValue(known)
    bar.setTextVisible(False)
    bar.setFixedWidth(90)
    row.addWidget(bar)

    label = QLabel(f"{known} / {total} known")
    row.addWidget(label)
    return cell


class AddChildScreen(QWidget):
    def __init__(self, conn, on_done, on_cancel):
        super().__init__()
        self.conn = conn
        self.on_done = on_done
        self.checklist_boxes: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        title = QLabel("Add a Child")
        title.setObjectName("HeaderLabel")
        layout.addWidget(title)

        form = QHBoxLayout()
        form.addWidget(QLabel("Child's name:"))
        self.name_edit = QLineEdit()
        self.name_edit.setFixedWidth(220)
        form.addWidget(self.name_edit)
        form.addSpacing(24)
        form.addWidget(QLabel("Year group:"))
        self.year_edit = QLineEdit()
        self.year_edit.setFixedWidth(120)
        form.addWidget(self.year_edit)
        form.addStretch(1)
        layout.addLayout(form)

        layout.addWidget(QLabel("Which word list are they currently on?"))
        tier_row = QHBoxLayout()
        self.tier_group = QButtonGroup(self)
        self.tier_buttons: dict[str, QRadioButton] = {}
        for i, tier in enumerate(TIERS):
            radio = QRadioButton(tier.label)
            if i == 0:
                radio.setChecked(True)
            radio.toggled.connect(lambda checked, t=tier.key: checked and self._rebuild_checklist(t))
            self.tier_group.addButton(radio)
            self.tier_buttons[tier.key] = radio
            tier_row.addWidget(radio)
        tier_row.addStretch(1)
        layout.addLayout(tier_row)

        hint = QLabel(
            "Tick every word they already know from that list - everything left unticked\n"
            "is what the app will start introducing, in list order."
        )
        hint.setObjectName("MutedLabel")
        layout.addWidget(hint)

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Find:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Type a word, then press Enter to tick it as known")
        self.search_edit.textChanged.connect(self._filter_checklist)
        self.search_edit.returnPressed.connect(self._search_enter)
        search_row.addWidget(self.search_edit, 1)
        print_btn = QPushButton("\U0001f5a8 Print blank checklist...")
        print_btn.clicked.connect(self._print_checklist)
        search_row.addWidget(print_btn)
        scan_btn = QPushButton("\U0001f4f7 Import from scan...")
        scan_btn.clicked.connect(self._import_scan)
        search_row.addWidget(scan_btn)
        layout.addLayout(search_row)

        self.checklist_area = QScrollArea()
        self.checklist_area.setWidgetResizable(True)
        layout.addWidget(self.checklist_area, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(on_cancel)
        buttons.addWidget(cancel_btn)
        add_btn = QPushButton("Add child")
        add_btn.setObjectName("AccentButton")
        add_btn.clicked.connect(self._submit)
        buttons.addWidget(add_btn)
        layout.addLayout(buttons)

        self._rebuild_checklist(TIERS[0].key)

    def _current_tier_key(self) -> str:
        for key, radio in self.tier_buttons.items():
            if radio.isChecked():
                return key
        return TIERS[0].key

    def _rebuild_checklist(self, tier_key: str) -> None:
        self.checklist_boxes = {}
        tier = TIERS_BY_KEY[tier_key]

        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(2)
        # Column-major: each column reads top-to-bottom in list order (word 1, 2, 3...
        # down column 1, then continuing at the top of column 2), rather than hopping
        # CHECKLIST_COLUMNS words at a time - much faster to follow against a paper list.
        rows = -(-len(tier.words) // CHECKLIST_COLUMNS)  # ceil division
        for i, word in enumerate(tier.words):
            box = QCheckBox(word)
            self.checklist_boxes[word] = box
            col, row = divmod(i, rows)
            grid.addWidget(box, row, col)
        grid.setColumnStretch(CHECKLIST_COLUMNS, 1)

        self.checklist_area.setWidget(inner)
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)

    def _filter_checklist(self, text: str) -> None:
        needle = text.strip().lower()
        for word, box in self.checklist_boxes.items():
            box.setVisible(not needle or needle in word.lower())

    def _search_enter(self) -> None:
        visible = [box for box in self.checklist_boxes.values() if box.isVisible()]
        if len(visible) == 1:
            visible[0].setChecked(True)
            self.search_edit.clear()

    def _submit(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            show_error(self, "Check your details", "Please enter the child's name.")
            return
        known = {word for word, box in self.checklist_boxes.items() if box.isChecked()}
        try:
            db.add_child(self.conn, name, self.year_edit.text(), self._current_tier_key(), known)
        except ValueError as exc:
            show_error(self, "Couldn't add child", str(exc))
            return
        self.on_done()

    def _print_checklist(self) -> None:
        from .checklist_sheet import export_checklist_pdf

        tier_key = self._current_tier_key()
        tier = TIERS_BY_KEY[tier_key]
        default_name = f"{_safe_filename(tier.label)}_checklist.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Save blank checklist", default_name, "PDF files (*.pdf)")
        if not path:
            return
        try:
            export_checklist_pdf(tier_key, path, child_name=self.name_edit.text().strip())
        except OSError as exc:
            show_error(self, "Couldn't save the checklist", str(exc))
            return
        if ask_yes_no(self, "Checklist saved", "Checklist saved. Open the folder now?"):
            _open_folder(os.path.dirname(path) or os.getcwd())

    def _import_scan(self) -> None:
        from .scan_import_ui import ScanImportDialog

        tier_key = self._current_tier_key()
        dlg = ScanImportDialog(self, tier_key)
        if dlg.exec() != QDialog.Accepted or dlg.result_known_words is None:
            return

        known = dlg.result_known_words
        for word, box in self.checklist_boxes.items():
            if word in known:
                box.setChecked(True)

        if known:
            show_info(
                self, "Scan read",
                f"Marked {len(known)} word(s) as known from the scan. "
                "Double-check the list below before adding the child.",
            )
        else:
            show_info(self, "Scan read", "No ticked boxes were found on the scanned page(s).")


class RetestDialog(QDialog):
    """Re-run the known-words checklist for a child who's already on the
    system - on paper (print, hand-tick, scan back in) or straight on the
    PC. Whatever's ticked when you save becomes the new source of truth
    for their current word list: a word you leave unticked that was
    previously known goes back to learning."""

    def __init__(self, parent, tier_key: str, child_name: str, currently_known: set[str]):
        super().__init__(parent)
        self.tier_key = tier_key
        self.child_name = child_name
        self.checklist_boxes: dict[str, QCheckBox] = {}
        self.result_known_words: set[str] | None = None

        tier = TIERS_BY_KEY[tier_key]
        self.setWindowTitle(f"Retake known-words test - {tier.label}")
        self.setMinimumSize(620, 520)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "Tick every word they know right now - you can type the test out on this screen,\n"
            "or print it, do it on paper, and scan or photograph it back in below."
        ))

        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Find:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Type a word, then press Enter to tick it as known")
        self.search_edit.textChanged.connect(self._filter_checklist)
        self.search_edit.returnPressed.connect(self._search_enter)
        search_row.addWidget(self.search_edit, 1)
        print_btn = QPushButton("\U0001f5a8 Print checklist (pre-filled)...")
        print_btn.clicked.connect(self._print_checklist)
        search_row.addWidget(print_btn)
        scan_btn = QPushButton("\U0001f4f7 Import from scan...")
        scan_btn.clicked.connect(self._import_scan)
        search_row.addWidget(scan_btn)
        layout.addLayout(search_row)

        self.checklist_area = QScrollArea()
        self.checklist_area.setWidgetResizable(True)
        layout.addWidget(self.checklist_area, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        save_btn = QPushButton("Save as new known words")
        save_btn.setObjectName("AccentButton")
        save_btn.clicked.connect(self._submit)
        buttons.addWidget(save_btn)
        layout.addLayout(buttons)

        self._build_checklist(currently_known)

    def _build_checklist(self, currently_known: set[str]) -> None:
        tier = TIERS_BY_KEY[self.tier_key]
        inner = QWidget()
        grid = QGridLayout(inner)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(2)
        rows = -(-len(tier.words) // CHECKLIST_COLUMNS)  # ceil division
        for i, word in enumerate(tier.words):
            box = QCheckBox(word)
            box.setChecked(word in currently_known)
            self.checklist_boxes[word] = box
            col, row = divmod(i, rows)
            grid.addWidget(box, row, col)
        grid.setColumnStretch(CHECKLIST_COLUMNS, 1)
        self.checklist_area.setWidget(inner)

    def _filter_checklist(self, text: str) -> None:
        needle = text.strip().lower()
        for word, box in self.checklist_boxes.items():
            box.setVisible(not needle or needle in word.lower())

    def _search_enter(self) -> None:
        visible = [box for box in self.checklist_boxes.values() if box.isVisible()]
        if len(visible) == 1:
            visible[0].setChecked(True)
            self.search_edit.clear()

    def _print_checklist(self) -> None:
        from .checklist_sheet import export_checklist_pdf

        tier = TIERS_BY_KEY[self.tier_key]
        default_name = f"{_safe_filename(self.child_name)}_{_safe_filename(tier.label)}_retest.pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Save checklist", default_name, "PDF files (*.pdf)")
        if not path:
            return
        known = {word for word, box in self.checklist_boxes.items() if box.isChecked()}
        try:
            export_checklist_pdf(self.tier_key, path, child_name=self.child_name, known_words=known)
        except OSError as exc:
            show_error(self, "Couldn't save the checklist", str(exc))
            return
        if ask_yes_no(self, "Checklist saved", "Checklist saved. Open the folder now?"):
            _open_folder(os.path.dirname(path) or os.getcwd())

    def _import_scan(self) -> None:
        from .scan_import_ui import ScanImportDialog

        dlg = ScanImportDialog(self, self.tier_key)
        if dlg.exec() != QDialog.Accepted or dlg.result_known_words is None:
            return

        known = dlg.result_known_words
        for word, box in self.checklist_boxes.items():
            box.setChecked(word in known)

        show_info(
            self, "Scan read",
            f"Marked {len(known)} word(s) as known from the scan. "
            "Double-check the list below, then click \"Save as new known words\".",
        )

    def _submit(self) -> None:
        self.result_known_words = {word for word, box in self.checklist_boxes.items() if box.isChecked()}
        self.accept()


class ChildScreen(QWidget):
    def __init__(self, conn, child_id: int, on_back):
        super().__init__()
        self.conn = conn
        self.child_id = child_id
        self.on_back = on_back
        self.output_dir = DEFAULT_OUTPUT_DIR
        self.current_words: list[str] = []

        self._layout = QVBoxLayout(self)
        self._layout.setSpacing(12)
        self._build()

    def _child(self):
        return db.get_child(self.conn, self.child_id)

    def _edit_name(self) -> None:
        child = self._child()
        if child is None:
            return
        name, ok = QInputDialog.getText(self, "Edit name", "Child's name:", text=child["name"])
        if not ok:
            return
        name = name.strip()
        if not name:
            show_error(self, "Check the name", "The name can't be empty.")
            return
        db.rename_child(self.conn, self.child_id, name, child["year_group"] or "")
        self._build()

    def _clear(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()

    def _build(self) -> None:
        self._clear()

        child = self._child()
        if child is None:
            self._layout.addWidget(QLabel("This child no longer exists."))
            back_btn = QPushButton("Back to children")
            back_btn.clicked.connect(self.on_back)
            self._layout.addWidget(back_btn)
            self._layout.addStretch(1)
            return

        tier = TIERS_BY_KEY[child["current_tier"]]
        known = len(db.known_words(self.conn, self.child_id, tier.key))
        total = len(tier.words)

        back_btn = QPushButton("← Back")
        back_btn.clicked.connect(self.on_back)
        back_row = QHBoxLayout()
        back_row.addWidget(back_btn)
        back_row.addStretch(1)
        self._layout.addLayout(back_row)

        name_row = QHBoxLayout()
        name_label = QLabel(child["name"])
        name_label.setObjectName("HeaderLabel")
        name_row.addWidget(name_label)
        edit_name_btn = QPushButton("✎ Edit name")
        edit_name_btn.clicked.connect(self._edit_name)
        name_row.addWidget(edit_name_btn)
        name_row.addStretch(1)
        play_btn = QPushButton("\U0001f3ae  Play games!")
        play_btn.setObjectName("ArcadeButton")
        play_btn.setToolTip("Open the Word Arcade with this week's words")
        play_btn.clicked.connect(self._open_arcade)
        name_row.addWidget(play_btn)
        self._layout.addLayout(name_row)

        subtitle = f"{child['year_group'] or 'No year group set'}  ·  {tier.label}  ·  {known} / {total} known"
        subtitle_label = QLabel(subtitle)
        subtitle_label.setObjectName("MutedLabel")
        self._layout.addWidget(subtitle_label)

        tabs = QTabWidget()
        tabs.addTab(self._build_sheets_tab(), "This Week's Sheets")
        tabs.addTab(self._build_progress_tab(), "Progress")
        tabs.addTab(self._build_games_tab(), "Games")
        tabs.addTab(self._build_history_tab(), "History")
        self._layout.addWidget(tabs, 1)

    # ------------------------------------------------------------------
    # Sheets tab
    # ------------------------------------------------------------------
    def _build_sheets_tab(self) -> QWidget:
        # Scrolls instead of squashing when the window is short - squeezed rows clip their text.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        tab = QWidget()
        scroll.setWidget(tab)
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(14)

        self.current_words = db.week_words(self.conn, self.child_id, rng=random.Random())

        words_box = QGroupBox("Next sheet will use")
        words_layout = QVBoxLayout(words_box)
        self.words_label = QLabel()
        self.words_label.setStyleSheet("font-size: 12pt;")
        words_layout.addWidget(self.words_label)
        self._refresh_words_label()

        explainer = QLabel(
            "Practice words are picked automatically: struggling words first, then new ones in a random\n"
            "order, never two look-alikes together. Shuffle either set if you'd like different words."
        )
        explainer.setObjectName("MutedLabel")
        words_layout.addWidget(explainer)

        n_practice, n_known = db.word_counts(self._child())
        counts_row = QHBoxLayout()
        counts_row.addWidget(QLabel("Practice words:"))
        self.practice_spin = QSpinBox()
        self.practice_spin.setRange(1, db.MAX_WORDS_EACH)
        self.practice_spin.setValue(n_practice)
        counts_row.addWidget(self.practice_spin)
        counts_row.addSpacing(16)
        counts_row.addWidget(QLabel("Known words:"))
        self.known_spin = QSpinBox()
        self.known_spin.setRange(0, db.MAX_WORDS_EACH)
        self.known_spin.setValue(n_known)
        counts_row.addWidget(self.known_spin)
        tip = "How many of each go on this child's sheets and games - changing these picks a fresh set of words."
        self.practice_spin.setToolTip(tip)
        self.known_spin.setToolTip(tip)
        counts_row.addStretch(1)
        self.practice_spin.valueChanged.connect(self._word_counts_changed)
        self.known_spin.valueChanged.connect(self._word_counts_changed)

        shuffle_unknown_btn = QPushButton("\U0001f500 Shuffle unknown words")
        shuffle_unknown_btn.setToolTip("Pick a new random set of practice words from every word this child doesn't know yet.")
        shuffle_unknown_btn.clicked.connect(self._shuffle_unknown)
        shuffle_btn = QPushButton("\U0001f500 Shuffle known words")
        shuffle_btn.clicked.connect(self._shuffle_known)
        choose_btn = QPushButton("\U0001f3af Choose words myself...")
        choose_btn.clicked.connect(self._choose_words_manually)
        shuffle_row = QHBoxLayout()
        shuffle_row.addWidget(shuffle_unknown_btn)
        shuffle_row.addWidget(shuffle_btn)
        shuffle_row.addWidget(choose_btn)
        shuffle_row.addSpacing(24)
        shuffle_row.addLayout(counts_row)
        words_layout.addLayout(shuffle_row)
        layout.addWidget(words_box)

        retest_row = QHBoxLayout()
        retest_btn = QPushButton("\U0001f501 Retake known-words test...")
        retest_btn.clicked.connect(self._retake_known_words_test)
        retest_row.addWidget(retest_btn)
        retest_hint = QLabel("Testing them again? Update their whole known-words list here - on paper or on the PC.")
        retest_hint.setObjectName("MutedLabel")
        retest_row.addWidget(retest_hint)
        retest_row.addStretch(1)
        layout.addLayout(retest_row)

        output_box = QGroupBox("Save to")
        output_layout = QHBoxLayout(output_box)
        self.output_edit = QLineEdit(self.output_dir)
        self.output_edit.textChanged.connect(self._on_output_dir_changed)
        output_layout.addWidget(self.output_edit, 1)
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_output_dir)
        output_layout.addWidget(browse_btn)
        layout.addWidget(output_box)

        generate_btn = QPushButton("Generate sheets (probe sheet, word trail, matching pairs)")
        generate_btn.setObjectName("AccentButton")
        generate_btn.clicked.connect(self._generate_sheets)
        pairs_btn = QPushButton("\U0001f0cf Just the pairs sheet")
        pairs_btn.clicked.connect(self._generate_pairs_only)
        adventure_btn = QPushButton("\U0001f3b2 Adventure boards (4 themes)")
        adventure_btn.clicked.connect(self._generate_adventure_boards)
        export_btn = QPushButton("\U0001f4ca Export to Excel")
        export_btn.clicked.connect(self._export_excel)
        gen_row = QHBoxLayout()
        gen_row.addWidget(generate_btn)
        gen_row.addWidget(pairs_btn)
        gen_row.addWidget(adventure_btn)
        gen_row.addWidget(export_btn)
        gen_row.addStretch(1)
        layout.addLayout(gen_row)

        more_games_box = QGroupBox("More printable games (using the words above)")
        more_games_layout = QHBoxLayout(more_games_box)
        snakes_btn = QPushButton("\U0001f40d Snakes && Ladders board")
        snakes_btn.clicked.connect(self._generate_snakes_and_ladders)
        more_games_layout.addWidget(snakes_btn)
        bingo_btn = QPushButton("\U0001f3b1 Bingo cards")
        bingo_btn.clicked.connect(self._generate_bingo)
        more_games_layout.addWidget(bingo_btn)
        word_search_btn = QPushButton("\U0001f50d Word search")
        word_search_btn.clicked.connect(self._generate_word_search)
        more_games_layout.addWidget(word_search_btn)
        more_games_layout.addStretch(1)
        layout.addWidget(more_games_box)

        layout.addWidget(_hline())

        record_btn = QPushButton("Record this week's results →")
        record_btn.setObjectName("AccentButton")
        record_btn.clicked.connect(self._open_record_dialog)
        record_row = QHBoxLayout()
        record_row.addWidget(record_btn)
        record_row.addStretch(1)
        layout.addLayout(record_row)

        self.status_label = QLabel("")
        self.status_label.setStyleSheet("color: #2a6b2a;")
        layout.addWidget(self.status_label)

        layout.addStretch(1)
        return scroll

    def _split_words(self) -> tuple[list[str], list[str]]:
        known_pool = set(db.all_known_words(self.conn, self.child_id, self._child()["current_tier"]))
        practice = [w for w in self.current_words if w not in known_pool]
        known = [w for w in self.current_words if w in known_pool]
        return practice, known

    def _word_counts_changed(self) -> None:
        db.set_word_counts(self.conn, self.child_id, self.practice_spin.value(), self.known_spin.value())
        self.current_words = db.week_words(self.conn, self.child_id, rng=random.Random())
        self._refresh_words_label()

    def _refresh_words_label(self) -> None:
        practice, known = self._split_words()
        self.words_label.setText(
            "Practising: " + ", ".join(practice) + "   ·   Known: " + ", ".join(known)
        )

    def _shuffle_known(self) -> None:
        tier_key = self._child()["current_tier"]
        known_pool = db.all_known_words(self.conn, self.child_id, tier_key)
        from .tracking import pick_known_words

        practice, _known = self._split_words()
        n_known = db.word_counts(self._child())[1]
        self.current_words = practice + pick_known_words(known_pool, random.Random(), n_known)
        db.set_week_words(self.conn, self.child_id, self.current_words)
        self._refresh_words_label()

    def _shuffle_unknown(self) -> None:
        from .tracking import shuffle_practice_words

        tier_key = self._child()["current_tier"]
        learning_pool = [s.word for s in db.learning_words(self.conn, self.child_id, tier_key)]
        practice, known = self._split_words()
        n_practice = db.word_counts(self._child())[0]
        rng = random.Random()
        new_practice = shuffle_practice_words(learning_pool, rng, n_practice)
        # avoid handing back the very same set when there's any choice
        for _ in range(5):
            if set(new_practice) != set(practice) or len(learning_pool) <= n_practice:
                break
            new_practice = shuffle_practice_words(learning_pool, rng, n_practice)
        self.current_words = new_practice + known
        db.set_week_words(self.conn, self.child_id, self.current_words)
        self._refresh_words_label()

    def _choose_words_manually(self) -> None:
        tier_key = self._child()["current_tier"]
        learning_pool = [s.word for s in db.learning_words(self.conn, self.child_id, tier_key)]
        known_pool = db.all_known_words(self.conn, self.child_id, tier_key)

        practice, known = self._split_words()
        n_practice, n_known = db.word_counts(self._child())
        dlg = ChooseWordsDialog(
            self, learning_pool, known_pool,
            preselected_practice=practice, preselected_known=known,
            n_practice=n_practice, n_known=n_known,
        )
        if dlg.exec() == QDialog.Accepted and dlg.chosen_words is not None:
            self.current_words = dlg.chosen_words
            db.set_week_words(self.conn, self.child_id, self.current_words)
            self._refresh_words_label()

    def _retake_known_words_test(self) -> None:
        child = self._child()
        tier_key = child["current_tier"]
        currently_known = set(db.known_words(self.conn, self.child_id, tier_key))

        dlg = RetestDialog(self, tier_key, child["name"], currently_known)
        if dlg.exec() != QDialog.Accepted or dlg.result_known_words is None:
            return

        db.update_known_words(self.conn, self.child_id, tier_key, dlg.result_known_words)
        self._build()

    def _on_output_dir_changed(self, text: str) -> None:
        self.output_dir = text

    def _browse_output_dir(self) -> None:
        chosen = QFileDialog.getExistingDirectory(self, "Choose a folder", self.output_edit.text() or os.getcwd())
        if chosen:
            self.output_edit.setText(chosen)

    def _generate_sheets(self) -> None:
        child = self._child()
        output_dir = os.path.join(
            self.output_edit.text().strip() or DEFAULT_OUTPUT_DIR, _safe_filename(child["name"])
        )
        try:
            os.makedirs(output_dir, exist_ok=True)
        except OSError as exc:
            show_error(self, "Can't use that folder", f"Couldn't create the output folder:\n{exc}")
            return

        words = list(self.current_words)
        date_str = datetime.date.today().strftime("%d/%m/%Y")
        base = _safe_filename(child["name"])

        try:
            sheets = build_probe_sheets(
                child_name=child["name"], words=words, num_sheets=1, rows=4, cols=5, date_str=date_str
            )
            export_pdf(sheets, os.path.join(output_dir, f"{base}_probe_sheet.pdf"))
            export_docx(sheets, os.path.join(output_dir, f"{base}_probe_sheet.docx"))

            trail = build_word_trail(child["name"], words)
            export_word_trail_pdf(trail, os.path.join(output_dir, f"{base}_word_trail.pdf"), page_size="A4")
            export_word_trail_docx(trail, os.path.join(output_dir, f"{base}_word_trail.docx"), page_size="A4")

            pairs = build_pairs_card_sheet(child["name"], words, date_str)
            export_pairs_cards_pdf(pairs, os.path.join(output_dir, f"{base}_matching_pairs.pdf"))
            export_pairs_cards_docx(pairs, os.path.join(output_dir, f"{base}_matching_pairs.docx"))
        except (ValueError, OSError) as exc:
            show_error(self, "Couldn't generate the sheets", str(exc))
            return

        db.set_last_sheet(self.conn, self.child_id, words, date_str)
        self.status_label.setText(f"Done! 6 files saved in {output_dir}")
        if ask_yes_no(self, "Sheets created", "Sheets created. Open the folder now?"):
            _open_folder(output_dir)

    def _generate_pairs_only(self) -> None:
        child = self._child()
        output_dir = os.path.join(
            self.output_edit.text().strip() or DEFAULT_OUTPUT_DIR, _safe_filename(child["name"])
        )
        try:
            os.makedirs(output_dir, exist_ok=True)
        except OSError as exc:
            show_error(self, "Can't use that folder", f"Couldn't create the output folder:\n{exc}")
            return

        words = list(self.current_words)
        date_str = datetime.date.today().strftime("%d/%m/%Y")
        base = _safe_filename(child["name"])

        try:
            pairs = build_pairs_card_sheet(child["name"], words, date_str)
            export_pairs_cards_pdf(pairs, os.path.join(output_dir, f"{base}_matching_pairs.pdf"))
            export_pairs_cards_docx(pairs, os.path.join(output_dir, f"{base}_matching_pairs.docx"))
        except (ValueError, OSError) as exc:
            show_error(self, "Couldn't generate the pairs sheet", str(exc))
            return

        self.status_label.setText(f"Done! Pairs sheet saved in {output_dir}")
        if ask_yes_no(self, "Pairs sheet created", "Pairs sheet created. Open the folder now?"):
            _open_folder(output_dir)

    def _prep_output_dir(self, child) -> str | None:
        output_dir = os.path.join(
            self.output_edit.text().strip() or DEFAULT_OUTPUT_DIR, _safe_filename(child["name"])
        )
        try:
            os.makedirs(output_dir, exist_ok=True)
        except OSError as exc:
            show_error(self, "Can't use that folder", f"Couldn't create the output folder:\n{exc}")
            return None
        return output_dir

    def _generate_adventure_boards(self) -> None:
        child = self._child()
        output_dir = self._prep_output_dir(child)
        if output_dir is None:
            return
        base = _safe_filename(child["name"])
        try:
            boards = build_adventure_boards(child["name"], list(self.current_words), theme="mix", count=4)
            export_adventure_pdf(boards, os.path.join(output_dir, f"{base}_adventure_boards.pdf"))
            export_adventure_docx(boards, os.path.join(output_dir, f"{base}_adventure_boards.docx"))
        except (ValueError, OSError) as exc:
            show_error(self, "Couldn't generate the boards", str(exc))
            return
        self.status_label.setText(f"Done! Adventure boards saved in {output_dir}")
        if ask_yes_no(self, "Boards created", "Adventure boards created. Open the folder now?"):
            _open_folder(output_dir)

    def _generate_snakes_and_ladders(self) -> None:
        child = self._child()
        output_dir = self._prep_output_dir(child)
        if output_dir is None:
            return
        base = _safe_filename(child["name"])
        try:
            board = build_snakes_and_ladders_board(child["name"], list(self.current_words))
            export_board_pdf(board, os.path.join(output_dir, f"{base}_snakes_and_ladders.pdf"))
            export_board_docx(board, os.path.join(output_dir, f"{base}_snakes_and_ladders.docx"))
        except (ValueError, OSError) as exc:
            show_error(self, "Couldn't generate the board", str(exc))
            return
        self.status_label.setText(f"Done! Snakes & Ladders board saved in {output_dir}")
        if ask_yes_no(self, "Board created", "Snakes & Ladders board created. Open the folder now?"):
            _open_folder(output_dir)

    def _generate_bingo(self) -> None:
        child = self._child()
        output_dir = self._prep_output_dir(child)
        if output_dir is None:
            return
        base = _safe_filename(child["name"])
        date_str = datetime.date.today().strftime("%d/%m/%Y")
        try:
            cards = build_bingo_cards(child["name"], list(self.current_words), date_str)
            export_bingo_pdf(cards, os.path.join(output_dir, f"{base}_bingo.pdf"))
            export_bingo_docx(cards, os.path.join(output_dir, f"{base}_bingo.docx"))
        except (ValueError, OSError) as exc:
            show_error(self, "Couldn't generate the bingo cards", str(exc))
            return
        self.status_label.setText(f"Done! Bingo cards saved in {output_dir}")
        if ask_yes_no(self, "Bingo cards created", "Bingo cards created. Open the folder now?"):
            _open_folder(output_dir)

    def _generate_word_search(self) -> None:
        child = self._child()
        output_dir = self._prep_output_dir(child)
        if output_dir is None:
            return
        base = _safe_filename(child["name"])
        try:
            puzzle = build_word_search(child["name"], list(self.current_words))
            export_word_search_pdf(puzzle, os.path.join(output_dir, f"{base}_word_search.pdf"))
            export_word_search_docx(puzzle, os.path.join(output_dir, f"{base}_word_search.docx"))
        except (ValueError, OSError) as exc:
            show_error(self, "Couldn't generate the word search", str(exc))
            return
        self.status_label.setText(f"Done! Word search saved in {output_dir}")
        if ask_yes_no(self, "Word search created", "Word search created. Open the folder now?"):
            _open_folder(output_dir)

    # ------------------------------------------------------------------
    # Games tab
    # ------------------------------------------------------------------
    def _build_games_tab(self) -> QWidget:
        from .games_ui import GamesTab

        # A provider rather than the list itself, so the games always use
        # the words currently shown (after a shuffle / hand-pick too).
        self.games_tab = GamesTab(self, self.conn, self.child_id, lambda: list(self.current_words), self._child()["name"])
        return self.games_tab

    def _open_arcade(self) -> None:
        from .games_ui import open_arcade

        open_arcade(self, self.conn, self.child_id, self._child()["name"], list(self.current_words))
        if getattr(self, "games_tab", None) is not None:
            self.games_tab.hub.refresh()

    def _export_excel(self) -> None:
        from .excel_export import export_child_report

        child = self._child()
        output_dir = self.output_edit.text().strip() or DEFAULT_OUTPUT_DIR
        try:
            os.makedirs(output_dir, exist_ok=True)
        except OSError as exc:
            show_error(self, "Can't use that folder", f"Couldn't create the output folder:\n{exc}")
            return

        path = os.path.join(output_dir, f"{_safe_filename(child['name'])}_report.xlsx")
        try:
            export_child_report(self.conn, self.child_id, path)
        except (ValueError, OSError) as exc:
            show_error(self, "Couldn't export the report", str(exc))
            return

        self.status_label.setText(f"Done! Report saved to {path}")
        if ask_yes_no(self, "Report exported", "Excel report created. Open the folder now?"):
            _open_folder(output_dir)

    # ------------------------------------------------------------------
    # Record results
    # ------------------------------------------------------------------
    def _open_record_dialog(self) -> None:
        words = db.get_last_sheet_words(self.conn, self.child_id) or self.current_words
        dlg = RecordResultsDialog(self, self.conn, self.child_id, words, on_saved=self._on_recorded)
        dlg.exec()

    def _on_recorded(self) -> None:
        self._build()

    # ------------------------------------------------------------------
    # History tab
    # ------------------------------------------------------------------
    def _build_progress_tab(self) -> QWidget:
        from .progress_report import kind_label

        data = db.progress_summary(self.conn, self.child_id)
        tab = QWidget()
        outer = QVBoxLayout(tab)
        outer.setContentsMargins(12, 12, 12, 12)

        top = QHBoxLayout()
        summary = QLabel(
            f"<b>Known at first assessment:</b> {data['known_at_start']} / {data['tier_total']} &nbsp;&nbsp; "
            f"<b>Known now:</b> {len(data['known_now'])} / {data['tier_total']} &nbsp;&nbsp; "
            f"<b>Learned through practice:</b> {len(data['learned'])} &nbsp;&nbsp; "
            f"<b>Practice sessions:</b> {data['sessions']}"
        )
        summary.setWordWrap(True)
        top.addWidget(summary, 1)
        print_btn = QPushButton("\U0001f5a8 Print progress report (PDF)...")
        print_btn.setObjectName("AccentButton")
        print_btn.clicked.connect(self._export_progress_report)
        top.addWidget(print_btn)
        outer.addLayout(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(8)

        def heading(t: str) -> None:
            lab = QLabel(t)
            lab.setObjectName("SubHeaderLabel")
            layout.addWidget(lab)

        def wrapped(t: str) -> None:
            lab = QLabel(t)
            lab.setWordWrap(True)
            lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
            layout.addWidget(lab)

        heading("Known-words assessments")
        for a in data["assessments"]:
            extra = ""
            if a["kind"] == "retest":
                extra = f" &nbsp; <span style='color:#2a6b2a'><b>+{len(a['gained'])} new:</b> {', '.join(a['gained']) or 'none'}</span>"
            wrapped(f"<b>{a['date']} - {kind_label(a['kind'])}</b> ({len(a['known'])} known){extra}"
                    f"<br><span style='color:#555'>{', '.join(a['known']) or 'none'}</span>")

        heading("Words practised")
        table = QTableWidget(len(data["practised"]), 5)
        table.setHorizontalHeaderLabels(["Word", "First practised", "Times practised", "Times correct", "Now"])
        table.verticalHeader().setVisible(False)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        for r, row in enumerate(data["practised"]):
            now = "Known" if row["status"] == db.STATUS_KNOWN else "Still learning"
            for c, val in enumerate([row["word"], row["first"], str(row["seen"]), str(row["correct"]), now]):
                table.setItem(r, c, QTableWidgetItem(val))
        table.horizontalHeader().setStretchLastSection(True)
        table.setMinimumHeight(min(420, 34 + 30 * max(1, len(data["practised"]))))
        layout.addWidget(table)
        if not data["practised"]:
            wrapped("No practice sessions recorded yet.")

        heading(f"Words learned through practice ({len(data['learned'])})")
        wrapped(", ".join(data["learned"]) or "None yet.")
        heading(f"All words known now ({len(data['known_now'])})")
        wrapped(", ".join(data["known_now"]) or "None yet.")
        layout.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)
        return tab

    def _export_progress_report(self) -> None:
        from .progress_report import export_progress_report

        child = self._child()
        default = os.path.join(self.output_edit.text().strip() or DEFAULT_OUTPUT_DIR,
                               f"{_safe_filename(child['name'])}_progress_report.pdf")
        path, _ = QFileDialog.getSaveFileName(self, "Save progress report", default, "PDF files (*.pdf)")
        if not path:
            return
        try:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            export_progress_report(self.conn, self.child_id, path)
        except OSError as exc:
            show_error(self, "Couldn't save the report", str(exc))
            return
        if ask_yes_no(self, "Report saved", "Progress report saved. Open the folder now?"):
            _open_folder(os.path.dirname(path) or os.getcwd())

    def _build_history_tab(self) -> QWidget:
        from .games_ui import GAME_LABELS, GAME_METRICS

        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(12, 12, 12, 12)

        sessions = db.get_sessions(self.conn, self.child_id)
        games = db.get_game_scores(self.conn, self.child_id)
        if not sessions and not games:
            empty = QLabel("No results recorded yet.")
            empty.setObjectName("MutedLabel")
            layout.addWidget(empty)
            layout.addStretch(1)
            return tab

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setSpacing(10)

        def section(title: str) -> None:
            label = QLabel(title)
            label.setObjectName("SubHeaderLabel")
            inner_layout.addWidget(label)

        if sessions:
            section("Weekly results")
        for session in sessions:
            # A plain card (not a QGroupBox, whose floating title can collide
            # with the first line at some Windows display-scaling settings).
            card = QFrame()
            card.setObjectName("Card")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 10, 14, 10)
            card_layout.setSpacing(4)

            bits = []
            if session["time_seconds"] is not None:
                bits.append(f"{session['time_seconds']}s")
            if session["correct_count"] is not None:
                bits.append(f"{session['correct_count']} correct")
            if session["error_count"] is not None:
                bits.append(f"{session['error_count']} errors")
            header = QLabel(f"<b>{session['date']}</b>" + ("&nbsp;&nbsp;·&nbsp;&nbsp;" + "  ·  ".join(bits) if bits else ""))
            header.setWordWrap(True)
            card_layout.addWidget(header)

            # All the words in one rich-text label that wraps onto as many
            # lines as it needs, so words can never overlap each other.
            parts = []
            for wr in db.get_session_words(self.conn, session["id"]):
                color = "#2a6b2a" if wr["correct"] else "#a03030"
                mark = "✓" if wr["correct"] else "✗"
                parts.append(f'<span style="color:{color}">{wr["word"]}&nbsp;{mark}</span>')
            if parts:
                words_label = QLabel("&nbsp;&nbsp;&nbsp; ".join(parts))
                words_label.setWordWrap(True)
                card_layout.addWidget(words_label)

            if session["notes"]:
                notes_label = QLabel(session["notes"])
                notes_label.setTextFormat(Qt.PlainText)
                notes_label.setWordWrap(True)
                notes_label.setObjectName("MutedLabel")
                card_layout.addWidget(notes_label)

            inner_layout.addWidget(card)

        if games:
            section("Games played")
            card = QFrame()
            card.setObjectName("Card")
            grid = QGridLayout(card)
            grid.setContentsMargins(14, 10, 14, 10)
            grid.setHorizontalSpacing(24)
            grid.setVerticalSpacing(6)
            for col, head in enumerate(("Date", "Game", "Score")):
                h = QLabel(f"<b>{head}</b>")
                grid.addWidget(h, 0, col)
            for row, g in enumerate(games[:40], start=1):
                grid.addWidget(QLabel(g["date"]), row, 0)
                grid.addWidget(QLabel(GAME_LABELS.get(g["game"], g["game"])), row, 1)
                metric = g["metric"] or GAME_METRICS.get(g["game"], "")
                grid.addWidget(QLabel(f"{g['score']:g}{metric}"), row, 2)
            grid.setColumnStretch(3, 1)
            inner_layout.addWidget(card)

        inner_layout.addStretch(1)
        scroll.setWidget(inner)
        layout.addWidget(scroll)
        return tab


class ChooseWordsDialog(QDialog):
    """Lets the user hand-pick this week's words instead of the automatic
    pick: n_practice from the words still being learned, n_known from the
    words already known. Falls back to fewer required picks if a pool is too
    small to offer that many (e.g. a brand-new child with nothing known yet)."""

    def __init__(
        self, parent: QWidget, learning_pool: list[str], known_pool: list[str],
        preselected_practice: list[str], preselected_known: list[str],
        n_practice: int = 3, n_known: int = 2,
    ):
        super().__init__(parent)
        self.setWindowTitle("Choose this week's words")
        self.setMinimumSize(620, 480)
        self.chosen_words: list[str] | None = None

        self.required_practice = min(n_practice, len(learning_pool))
        self.required_known = min(n_known, len(known_pool))

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            f"Pick {self.required_practice} practice word(s) and {self.required_known} known word(s) "
            "for this week's sheet."
        ))

        columns = QHBoxLayout()
        self.practice_boxes = self._build_column(
            columns, f"Practice words - pick {self.required_practice}", learning_pool, preselected_practice,
        )
        self.known_boxes = self._build_column(
            columns, f"Known words - pick {self.required_known}", known_pool, preselected_known,
        )
        layout.addLayout(columns, 1)

        self.count_label = QLabel("")
        self.count_label.setObjectName("MutedLabel")
        layout.addWidget(self.count_label)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        self.choose_btn = QPushButton("Use these words")
        self.choose_btn.setObjectName("AccentButton")
        self.choose_btn.clicked.connect(self._submit)
        buttons.addWidget(self.choose_btn)
        layout.addLayout(buttons)

        self._update_counts()

    def _build_column(
        self, parent_layout: QHBoxLayout, title: str, words: list[str], preselected: list[str],
    ) -> dict[str, QCheckBox]:
        box = QGroupBox(title)
        box_layout = QVBoxLayout(box)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setSpacing(2)

        checkboxes: dict[str, QCheckBox] = {}
        for word in words:
            cb = QCheckBox(word)
            cb.setChecked(word in preselected)
            cb.toggled.connect(self._update_counts)
            inner_layout.addWidget(cb)
            checkboxes[word] = cb
        inner_layout.addStretch(1)

        scroll.setWidget(inner)
        box_layout.addWidget(scroll)
        parent_layout.addWidget(box, 1)
        return checkboxes

    def _selected(self, boxes: dict[str, QCheckBox]) -> list[str]:
        return [word for word, box in boxes.items() if box.isChecked()]

    def _update_counts(self, *_args) -> None:
        practice_n = len(self._selected(self.practice_boxes))
        known_n = len(self._selected(self.known_boxes))
        self.count_label.setText(
            f"Selected: {practice_n}/{self.required_practice} practice   ·   "
            f"{known_n}/{self.required_known} known"
        )
        self.choose_btn.setEnabled(practice_n == self.required_practice and known_n == self.required_known)

    def _submit(self) -> None:
        self.chosen_words = self._selected(self.practice_boxes) + self._selected(self.known_boxes)
        self.accept()


class RecordResultsDialog(QDialog):
    def __init__(self, parent: QWidget, conn, child_id: int, words: list[str], on_saved):
        super().__init__(parent)
        self.setWindowTitle("Record this week's results")
        self.conn = conn
        self.child_id = child_id
        self.words = words
        self.on_saved = on_saved

        layout = QVBoxLayout(self)

        date_row = QHBoxLayout()
        date_row.addWidget(QLabel("Date:"))
        self.date_edit = QLineEdit(datetime.date.today().strftime("%d/%m/%Y"))
        self.date_edit.setFixedWidth(110)
        date_row.addWidget(self.date_edit)
        date_row.addStretch(1)
        layout.addLayout(date_row)

        layout.addWidget(QLabel("Tick each word they got right this time:"))
        self.word_boxes: dict[str, QCheckBox] = {}
        for word in words:
            box = QCheckBox(word)
            box.setChecked(True)
            self.word_boxes[word] = box
            layout.addWidget(box)

        numbers = QGridLayout()
        numbers.addWidget(QLabel("Time (seconds):"), 0, 0)
        self.time_edit = QLineEdit()
        self.time_edit.setFixedWidth(70)
        numbers.addWidget(self.time_edit, 0, 1)

        numbers.addWidget(QLabel("Correct (overall):"), 1, 0)
        self.correct_edit = QLineEdit()
        self.correct_edit.setFixedWidth(70)
        numbers.addWidget(self.correct_edit, 1, 1)

        numbers.addWidget(QLabel("Errors (overall):"), 2, 0)
        self.errors_edit = QLineEdit()
        self.errors_edit.setFixedWidth(70)
        numbers.addWidget(self.errors_edit, 2, 1)
        numbers.setColumnStretch(2, 1)
        layout.addLayout(numbers)

        layout.addWidget(QLabel("Notes:"))
        self.notes_edit = QTextEdit()
        self.notes_edit.setFixedHeight(70)
        layout.addWidget(self.notes_edit)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        buttons.addWidget(cancel_btn)
        save_btn = QPushButton("Save")
        save_btn.setObjectName("AccentButton")
        save_btn.clicked.connect(self._submit)
        buttons.addWidget(save_btn)
        layout.addLayout(buttons)

    def _parse_optional_int(self, value: str, label: str) -> int | None:
        value = value.strip()
        if not value:
            return None
        try:
            return int(value)
        except ValueError:
            raise ValueError(f"{label} must be a whole number.")

    def _submit(self) -> None:
        try:
            time_seconds = self._parse_optional_int(self.time_edit.text(), "Time")
            correct_count = self._parse_optional_int(self.correct_edit.text(), "Correct")
            error_count = self._parse_optional_int(self.errors_edit.text(), "Errors")
        except ValueError as exc:
            show_error(self, "Check your details", str(exc))
            return

        date_str = self.date_edit.text().strip() or datetime.date.today().strftime("%d/%m/%Y")
        word_results = [(word, box.isChecked()) for word, box in self.word_boxes.items()]
        notes = self.notes_edit.toPlainText().strip()

        before_tier = db.get_child(self.conn, self.child_id)["current_tier"]
        db.record_session(
            self.conn, self.child_id, date_str, word_results,
            time_seconds=time_seconds, correct_count=correct_count, error_count=error_count, notes=notes,
        )
        after = db.get_child(self.conn, self.child_id)

        self.accept()
        self.on_saved()
        if after["current_tier"] != before_tier:
            new_tier = TIERS_BY_KEY[after["current_tier"]]
            show_info(
                self.parent() or self,
                "Word list complete!",
                f"{after['name']} has learned every word on their current list and has "
                f"moved on to {new_tier.label}.",
            )


def main() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
