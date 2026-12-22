"""Shared dialogs and small helpers for the screens."""
from datetime import date

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout,
                               QLabel, QMessageBox, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

NAVY = "#12355b"
MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


class NoWheelFilter(QObject):
    """The mouse wheel never changes a number, date or drop-down list (a scroll over the settings changed the
    collection percentages by mistake): the wheel scrolls the page instead. Type the value or use the arrows."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel and isinstance(obj, (QAbstractSpinBox, QComboBox)):
            event.ignore()      # passed on to the parent, so the page still scrolls
            return True
        return False


STATUS_COLORS = {"كشف ناقص": "#b42318", "كشف جاهز": "#067647", "اترسل كشف": "#1d6fb8", "مطلوب مطابقة": "#b54708"}


def month_label(m):
    if m and m[5:7] == "YE":                 # a year-end reconciliation cycle: «2026-YE»
        return f"مطابقات نهاية العام {m[:4]}"
    return f"{MONTHS[int(m[5:7]) - 1]} {m[:4]}" if m else "—"


def info(parent, text):
    QMessageBox.information(parent, "معلومة", text)


def warn(parent, text):
    QMessageBox.warning(parent, "تنبيه", text)


def error(parent, text):
    QMessageBox.critical(parent, "خطأ", text)


def ask(parent, text):
    return QMessageBox.question(parent, "تأكيد", text) == QMessageBox.Yes


def ro(text, align_num=False):
    it = QTableWidgetItem("" if text is None else str(text))
    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
    if align_num:
        it.setTextAlignment(Qt.AlignAbsolute | Qt.AlignRight | Qt.AlignVCenter)
    return it


def money(v):
    if v is None:
        return "—"
    return "‎" + (f"({abs(v):,.2f})" if v < 0 else f"{v:,.2f}") + "‎"


CODE_HEADERS = ("رقم العميل",)


def copy_rows(t, what="code"):
    """Copy the selected rows to the clipboard: the customer numbers (one per line), number + name, or whole rows."""
    from PySide6.QtWidgets import QApplication
    rows = sorted({i.row() for i in t.selectedIndexes()}) or ([t.currentRow()] if t.currentRow() >= 0 else [])
    heads = [t.horizontalHeaderItem(c).text() if t.horizontalHeaderItem(c) else "" for c in range(t.columnCount())]
    code_col = next((c for c, h in enumerate(heads) if h in CODE_HEADERS), None)
    name_col = next((c for c, h in enumerate(heads) if h == "اسم العميل"), None)

    def text(r, c):
        it = t.item(r, c)
        return (it.text() if it else "").replace("\u200e", "").strip()
    if what == "code" and code_col is not None:
        lines = [text(r, code_col) for r in rows]
    elif what == "code_name" and code_col is not None:
        lines = [f"{text(r, code_col)}\t{text(r, name_col)}" if name_col is not None else text(r, code_col)
                 for r in rows]
    else:
        lines = ["\t".join(text(r, c) for c in range(t.columnCount())) for r in rows]
    QApplication.clipboard().setText("\n".join(lines))


def make_copyable(t):
    """Ctrl+C copies the customer numbers of the selected rows (or the rows themselves); right-click offers both."""
    from PySide6.QtGui import QAction, QKeySequence
    heads = [t.horizontalHeaderItem(c).text() if t.horizontalHeaderItem(c) else "" for c in range(t.columnCount())]
    has_code = any(h in CODE_HEADERS for h in heads)
    ctrl_c = QAction(t)
    ctrl_c.setShortcut(QKeySequence.Copy)
    ctrl_c.setShortcutContext(Qt.WidgetShortcut)
    ctrl_c.triggered.connect(lambda: copy_rows(t, "code" if has_code else "row"))
    t.addAction(ctrl_c)
    if has_code:
        for label, what in (("📋 نسخ رقم العميل", "code"), ("📋 نسخ الرقم والاسم", "code_name")):
            a = QAction(label, t)
            a.triggered.connect(lambda _=False, w=what: copy_rows(t, w))
            t.addAction(a)
    a = QAction("📋 نسخ الصف كاملًا", t)
    a.triggered.connect(lambda: copy_rows(t, "row"))
    t.addAction(a)
    t.setContextMenuPolicy(Qt.ActionsContextMenu)


def table_copy_actions(t, menu):
    """For screens with their own right-click menu: add the copy entries to it."""
    for a in t.actions():
        if a.text():
            menu.addAction(a)


def styled_table(cols):
    t = QTableWidget(0, len(cols))
    t.setHorizontalHeaderLabels(cols)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectRows)
    t.setAlternatingRowColors(True)
    t.setStyleSheet(f"QHeaderView::section {{ background:{NAVY}; color:white; font-weight:600; padding:4px; }}")
    make_copyable(t)
    return t


def color_item(it, color):
    it.setForeground(QColor(color))
    f = it.font()
    f.setBold(True)
    it.setFont(f)


class YearDialog(QDialog):
    """Which year is being closed (the year-end reconciliation cycle is one per year)."""

    def __init__(self, parent, title, default=None):
        super().__init__(parent)
        from ..cycles import default_year
        self.setWindowTitle(title)
        f = QFormLayout(self)
        self.year = QSpinBox()
        self.year.setRange(2020, 2100)
        self.year.setValue(int(default) if default else default_year())
        f.addRow("السنة المالية:", self.year)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def value(self):
        from ..cycles import month_key
        return month_key(self.year.value())


class MonthDialog(QDialog):
    def __init__(self, parent, title, default=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        d = date.today()
        default = default or f"{d.year:04d}-{d.month:02d}"
        f = QFormLayout(self)
        self.year = QSpinBox()
        self.year.setRange(2020, 2100)
        self.year.setValue(int(default[:4]))
        self.month = QComboBox()
        self.month.addItems(MONTHS)
        self.month.setCurrentIndex(int(default[5:7]) - 1)
        f.addRow("السنة:", self.year)
        f.addRow("الشهر:", self.month)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def value(self):
        return f"{self.year.value():04d}-{self.month.currentIndex() + 1:02d}"


def col_letter(i):
    s, i = "", i + 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


class ColumnMapDialog(QDialog):
    """Choose the column of each field; the choice is saved and reused next time."""

    def __init__(self, parent, rows, roles, labels, first, mapping, help_text):
        super().__init__(parent)
        self.rows = rows
        self.setWindowTitle("تحديد الأعمدة")
        self.resize(1100, 640)
        lay = QVBoxLayout(self)
        h = QLabel(help_text)
        h.setWordWrap(True)
        lay.addWidget(h)
        grid = QGridLayout()
        width = len(rows[0]) if rows else 0
        self.combos = {}
        for i, role in enumerate(roles):
            cb = QComboBox()
            cb.addItem("— غير موجود —", None)
            for c in range(width):
                hint = self._hint(c, first)
                cb.addItem(f"عمود {col_letter(c)}" + (f" — {hint}" if hint else ""), c)
            if mapping.get(role) is not None and mapping[role] < width:
                cb.setCurrentIndex(mapping[role] + 1)
            self.combos[role] = cb
            grid.addWidget(QLabel(labels[role]), i // 5 * 2, i % 5)
            grid.addWidget(cb, i // 5 * 2 + 1, i % 5)
        lay.addLayout(grid)
        row = QFormLayout()
        self.first = QSpinBox()
        self.first.setRange(1, max(1, len(rows)))
        self.first.setValue(first + 1)
        row.addRow("أول صف بيانات:", self.first)
        lay.addLayout(row)
        t = QTableWidget(min(len(rows), 40), width)
        t.setHorizontalHeaderLabels([col_letter(c) for c in range(width)])
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        for r in range(t.rowCount()):
            for c in range(width):
                v = rows[r][c]
                t.setItem(r, c, QTableWidgetItem("" if v is None else str(v)))
        t.resizeColumnsToContents()
        lay.addWidget(t, 1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def _hint(self, c, first):
        parts = [str(self.rows[r][c]).strip() for r in range(max(0, first - 2), first)
                 if self.rows[r][c] is not None and str(self.rows[r][c]).strip()]
        return " / ".join(parts)[:35]

    def mapping(self):
        return {r: cb.currentData() for r, cb in self.combos.items() if cb.currentData() is not None}

    def first_row(self):
        return self.first.value() - 1


class Progress:
    """A progress window with a counter and a percentage for every upload / load / send.
    Call the object with (done, total, text="") from inside a loop, or .step(percent, text) between the phases of
    a job that has no loop. Use it in a with-block: the window closes and the cursor comes back even on errors."""

    def __init__(self, parent, title):
        from PySide6.QtWidgets import QApplication, QProgressDialog
        self.dlg = QProgressDialog(title, None, 0, 100, parent)
        self.dlg.setWindowTitle("جاري العمل...")
        self.dlg.setWindowModality(Qt.WindowModal)
        self.dlg.setMinimumDuration(0)
        self.dlg.setAutoClose(False)
        self.dlg.setAutoReset(False)
        self.dlg.setMinimumWidth(480)
        self.title = title
        self.dlg.setValue(0)
        self.dlg.show()
        QApplication.setOverrideCursor(Qt.WaitCursor)
        self._cursor = True
        QApplication.processEvents()

    def __call__(self, done, total, text=""):
        from PySide6.QtWidgets import QApplication
        total = max(total, 1)
        pct = min(100, int(done * 100 / total))
        self.dlg.setMaximum(100)
        self.dlg.setValue(pct)
        self.dlg.setLabelText(f"{self.title}\n{done} من {total}  ({pct}%)" + (f"\n{text}" if text else ""))
        QApplication.processEvents()

    def step(self, pct, text=""):
        from PySide6.QtWidgets import QApplication
        pct = max(0, min(100, int(pct)))
        self.dlg.setValue(pct)
        self.dlg.setLabelText(f"{self.title}\n{text}  ({pct}%)" if text else f"{self.title}  ({pct}%)")
        QApplication.processEvents()

    def close(self):
        from PySide6.QtWidgets import QApplication
        self.dlg.close()
        if self._cursor:
            QApplication.restoreOverrideCursor()
            self._cursor = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
