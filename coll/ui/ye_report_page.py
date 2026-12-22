"""تقارير نهاية العام: the year-end reconciliation at a glance (balances, credit balances, sent, matched), by rep, with
the Excel report. Separate from the monthly dashboard."""
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from .. import ye_report
from .dashboard_page import Card
from .widgets import NAVY, error, money, month_label, ro, styled_table


class YearEndReportPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.rows = []
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("السنة:"))
        self.cycle_box = QComboBox()
        self.cycle_box.setMinimumWidth(220)
        self.cycle_box.currentIndexChanged.connect(self.refresh)
        top.addWidget(self.cycle_box)
        self.rep_lbl = QLabel("المندوب:")
        top.addWidget(self.rep_lbl)
        self.rep = QComboBox()
        self.rep.setMinimumWidth(240)
        self.rep.currentIndexChanged.connect(self.fill)
        top.addWidget(self.rep)
        top.addStretch()
        b = QPushButton("📊 تقرير نهاية العام Excel")
        b.clicked.connect(self.export)
        top.addWidget(b)
        lay.addLayout(top)

        grid = QGridLayout()
        specs = [("customers", "العملاء عليهم رصيد"), ("debit", "الأرصدة المدينة", "#1d6fb8"),
                 ("credit", "الأرصدة الدائنة ⚠", "#b42318"), ("statements", "الكشوف"),
                 ("sent", "المرسلة", "#1d6fb8"), ("matched", "مطابق", "#067647"),
                 ("not_matched", "غير مطابق", "#b42318"), ("waiting", "لم يرجع / لم يرد", "#b54708")]
        self.cards = {}
        for i, spec in enumerate(specs):
            card = Card(spec[1], spec[2] if len(spec) > 2 else NAVY)
            self.cards[spec[0]] = card
            grid.addWidget(card, i // 4, i % 4)
        lay.addLayout(grid)
        self.by_lbl = QLabel("حسب المندوب (اضغط مرتين على اسم لعرضه فقط)")
        self.by_lbl.setStyleSheet(f"color:{NAVY}; font-weight:700; margin-top:6px;")
        lay.addWidget(self.by_lbl)
        self.table = styled_table(["المندوب", "العملاء", "رصيد مدين", "رصيد دائن", "الدائنون", "أُرسل", "مطابق",
                                   "غير مطابق", "لم يرد", "لم يرجع بعد", "نسبة المطابقة"])
        self.table.doubleClicked.connect(self._pick_rep)
        lay.addWidget(self.table, 1)

    def load(self):
        cur = self.cycle_box.currentData()
        self.cycle_box.blockSignals(True)
        self.cycle_box.clear()
        for c in self.win.db.cycles("year_end"):
            self.cycle_box.addItem(month_label(c["month"]), c["month"])
        if cur:
            self.cycle_box.setCurrentIndex(max(0, self.cycle_box.findData(cur)))
        self.cycle_box.blockSignals(False)
        self.rep_lbl.setText(self.win.db.setting("term_rep") or "المندوب:")
        self.refresh()

    def cycle(self):
        m = self.cycle_box.currentData()
        return self.win.db.cycle(m) if m else None

    def refresh(self):
        cyc = self.cycle()
        self.rows = ye_report.customer_rows(self.win.db, cyc) if cyc else []
        cur = self.rep.currentText()
        self.rep.blockSignals(True)
        self.rep.clear()
        self.rep.addItem("الكل")
        self.rep.addItems(sorted({r["rep"] for r in self.rows}))
        self.rep.setCurrentIndex(max(0, self.rep.findText(cur)))
        self.rep.blockSignals(False)
        self.fill()

    def visible(self):
        rep = self.rep.currentText()
        return [r for r in self.rows if rep in ("", "الكل") or r["rep"] == rep]

    def fill(self):
        s = ye_report.summarize(self.visible())
        n = s["customers"] or 1
        self.cards["customers"].set(f"{s['customers']}")
        self.cards["debit"].set(money(s["debit_total"]), f"{s['debit_count']} عميل")
        self.cards["credit"].set(money(s["credit_total"]), f"{s['credit_count']} عميل — يحتاج مراجعة")
        self.cards["statements"].set(f"{s['statements']}", f"ناقص {s['missing']} — وصل موقعًا {s['signed']}")
        self.cards["sent"].set(f"{s['sent']}", f"{s['sent'] / n * 100:.0f}% من العملاء")
        self.cards["matched"].set(f"{s['مطابق']}", f"{s['done_pct'] * 100:.0f}% من العملاء")
        self.cards["not_matched"].set(f"{s['غير مطابق']}")
        self.cards["waiting"].set(f"{s['لم يرجع بعد'] + s['لم يرد']}", f"لم يرد {s['لم يرد']}")
        reps = ye_report.by_rep(self.visible())
        t = self.table
        t.setRowCount(len(reps))
        for i, r in enumerate(reps):
            t.setItem(i, 0, ro(r["rep"]))
            t.setItem(i, 1, ro(r["customers"], True))
            t.setItem(i, 2, ro(money(r["debit_total"]), True))
            t.setItem(i, 3, ro(money(r["credit_total"]), True))
            for c, key in ((4, "credit_count"), (5, "sent"), (6, "مطابق"), (7, "غير مطابق"), (8, "لم يرد"),
                           (9, "لم يرجع بعد")):
                t.setItem(i, c, ro(r[key], True))
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setValue(min(100, int(round(r["done_pct"] * 100))))
            bar.setFormat(f"{r['done_pct'] * 100:.0f}%")
            bar.setLayoutDirection(Qt.LeftToRight)
            t.setCellWidget(i, 10, bar)
        t.resizeColumnsToContents()
        t.setColumnWidth(10, 140)

    def _pick_rep(self, index):
        self.rep.setCurrentIndex(max(0, self.rep.findText(self.table.item(index.row(), 0).text())))

    def export(self):
        cyc = self.cycle()
        if not cyc:
            return
        rep = self.rep.currentText()
        rep = None if rep in ("", "الكل") else rep
        name = f"مطابقات نهاية العام {cyc['month'][:4]}" + (f" - {rep}" if rep else "") + ".xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "تقرير نهاية العام", os.path.join(os.path.expanduser("~"), name),
                                              "Excel (*.xlsx)")
        if not path:
            return
        try:
            ye_report.export_excel(self.win.db, cyc, path, rep)
        except Exception as e:  # noqa: BLE001
            error(self, f"تعذر إنشاء التقرير:\n{e}")
            return
        self.win.db.log("تقرير نهاية العام", os.path.basename(path), cycle_id=cyc["id"])
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
