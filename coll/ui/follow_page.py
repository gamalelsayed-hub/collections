"""Follow-up screen — Day 7 / 14 / 21: signed statements, receipts, the payment rule and the letters."""
import os

from PySide6.QtCore import QDate, QSettings, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QDateEdit, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout, QHBoxLayout, QInputDialog,
                               QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QSpinBox, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from .. import cycles, direct, mailer, receipts, stages
from .cycle_page import step_box
from .forms import attach_signed_form, open_signed_form
from .mail_preview import MailPreviewDialog
from .widgets import (NAVY, ColumnMapDialog, Progress, ask, color_item, error, info, money, month_label, ro, styled_table,
                      table_copy_actions, warn)

STATUS_COLORS = {"خطاب مالي": "#b54708", "خطاب قانوني — إيقاف بيع": "#b42318", "توجيه نهائي — بانتظار قرار المدير": "#7a271a", "تحت التفاوض": "#6941c6", "مستبعد": "#667085", "مطابق": "#067647",
                 "غير مطابق": "#b42318"}
# letter types that can replace each other for one customer
SWITCH = {"1004": "1004PN", "1004PN": "1004"}
COLS = ["✔", "رقم العميل", "اسم العميل", "المندوب", "الرصيد (الكشف)", "المتأخر يوم 1", "المسدد", "النسبة",
        "الرصيد بعد السداد", "المطابقة", "سبب عدم المطابقة", "الحالة", "الخطاب المقترح", "مبلغ الخطاب",
        "السبب / ملاحظات"]
C_MATCH, C_MREASON, C_AMOUNT = COLS.index("المطابقة"), COLS.index("سبب عدم المطابقة"), COLS.index("مبلغ الخطاب")
MATCH_FILTERS = ["الكل", "مطابق", "غير مطابق", "لم يرد", "لم يرجع بعد"]


def match_text(r):
    if r["matched"] == 1:
        return "مطابق"
    if r["matched"] == 0:
        return "غير مطابق"
    return "لم يرد" if (r.get("match_reason") or "").startswith("لم يرد") else "لم يرجع بعد"


def unmatched_reason(r):
    return "" if r["matched"] == 1 else (r.get("match_reason") or "").strip()


def pct_text(p):
    return f"{(p or 0) * 100:.0f}%"


class NegotiationDialog(QDialog):
    """Form 1002: settlement / scheduling agreement."""

    def __init__(self, parent, name, amount):
        super().__init__(parent)
        self.setWindowTitle(f"اتفاقية تسوية (1002) — {name}")
        f = QFormLayout(self)
        self.amount = QDoubleSpinBox()
        self.amount.setRange(0, 1e10)
        self.amount.setDecimals(2)
        self.amount.setGroupSeparatorShown(True)
        self.amount.setValue(amount)
        self.rep, self.title, self.id_no = QLineEdit(), QLineEdit(), QLineEdit()
        self.option = QComboBox()
        self.option.addItems(["الخيار الأول: أقساط", "الخيار الثاني: سحب نقدي مع 130%"])
        f.addRow("مبلغ المديونية:", self.amount)
        f.addRow("ممثل العميل:", self.rep)
        f.addRow("صفته:", self.title)
        f.addRow("رقم الهوية:", self.id_no)
        f.addRow("آلية التسوية:", self.option)
        grid = QGridLayout()
        self.inst = []
        today = QDate.currentDate()
        for i in range(4):
            a = QDoubleSpinBox()
            a.setRange(0, 1e10)
            a.setDecimals(2)
            a.setGroupSeparatorShown(True)
            d = QDateEdit(today.addDays(7 * (i + 1)))
            d.setCalendarPopup(True)
            d.setDisplayFormat("dd/MM/yyyy")
            grid.addWidget(QLabel(f"القسط {i + 1}:"), i, 0)
            grid.addWidget(a, i, 1)
            grid.addWidget(QLabel("بتاريخ"), i, 2)
            grid.addWidget(d, i, 3)
            self.inst.append((a, d))
        b = QPushButton("توزيع المبلغ على 4 أقساط متساوية")
        b.clicked.connect(self._split)
        f.addRow(grid)
        f.addRow(b)
        note = QLabel("أثناء التفاوض يُستثنى العميل من المراحل، وينبهك البرنامج إذا فات موعد قسط دون سداد.")
        note.setWordWrap(True)
        f.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("إصدار الاتفاقية")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def _split(self):
        part = round(self.amount.value() / 4, 2)
        for i, (a, _) in enumerate(self.inst):
            a.setValue(part if i < 3 else round(self.amount.value() - 3 * part, 2))

    def data(self):
        inst = [(a.value(), d.date().toString("yyyy-MM-dd")) for a, d in self.inst if a.value() > 0] \
            if self.option.currentIndex() == 0 else []
        return {"amount": self.amount.value(), "rep": self.rep.text().strip(), "title": self.title.text().strip(),
                "id_no": self.id_no.text().strip(), "option": self.option.currentIndex() + 1, "inst": inst}


class FollowPage(QWidget):
    def __init__(self, win, year_end=False):
        super().__init__()
        self.win = win
        self.year_end = year_end          # مطابقات نهاية العام: matching only (no receipts, letters stages or payment rule)
        self.kind = cycles.YEAR_END if year_end else cycles.NORMAL
        # the indexes of the «عرض» list: the year-end list has no «candidates for the stage» entry
        self.V_CAND, self.V_ALL, self.V_DIRECT = (-1, 0, 1) if year_end else (0, 1, 2)
        self.cycle = None
        self.rows = []
        self.packages = []
        self.kind_override = {}   # (cycle, code) → letter type chosen by the user for this issue
        self.undo_stack = []      # [(text, cycle id, snapshot)] — matching operations that can be undone
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("الدورة:"))
        self.cycle_box = QComboBox()
        self.cycle_box.setMinimumWidth(180)
        self.cycle_box.currentIndexChanged.connect(self._cycle_changed)
        top.addWidget(self.cycle_box)
        self.alert = QLabel()
        self.alert.setStyleSheet("color:#b42318; font-weight:700;")
        top.addWidget(self.alert, 1)
        lay.addLayout(top)

        steps = QHBoxLayout()
        b1, v1 = step_box("١) الكشوف الموقعة (المطابقات)")
        self.signed_info = QLabel("سمِّ كل ملف برقم العميل (مثل «18010274 - اسم العميل.pdf») وارفعها مرة واحدة. أو "
                                  "كليك يمين على العميل ← مطابق / غير مطابق. ضغطتين على خانة المطابقة تفتح الكشف.")
        self.signed_info.setWordWrap(True)
        v1.addWidget(self.signed_info)
        b = QPushButton("📥 رفع الكشوف الموقعة")
        b.clicked.connect(self.upload_signed)
        v1.addWidget(b)
        b = QPushButton("📂 فتح فولدر المطابقات (حسب المندوب)")
        b.setToolTip("كل كشف موقع يُحفظ في فولدر مندوبه، ويظهر أيضًا في مرفقات بطاقة العميل")
        b.clicked.connect(self.open_signed_folder)
        v1.addWidget(b)
        b = QPushButton("📋 تصدير أسماء ملفات المطابقات")
        b.setToolTip("Excel فيه لكل عميل اسم الملف المطلوب (الرقم - الاسم): انسخه وسمِّ به ملف المطابقة ثم ارفعها كلها مرة واحدة")
        b.clicked.connect(self.export_file_names)
        v1.addWidget(b)
        b = QPushButton("↶ تراجع عن آخر عملية مطابقة")
        b.setToolTip("يرجع العملاء كما كانوا قبل آخر «مطابق / غير مطابق / رفع كشوف موقعة / ملف المندوب» (Ctrl+Z)")
        b.clicked.connect(self.undo_match)
        self.undo_btn = b
        v1.addWidget(b)
        b = QPushButton("📥 رفع ملف حالة المطابقة من المندوب")
        b.setToolTip("ملف «قائمة العملاء» اللي في الملف المضغوط بعد ما يعبّي المندوب عمود حالة المطابقة والسبب")
        b.clicked.connect(self.upload_rep_sheet)
        v1.addWidget(b)
        v1.addStretch()
        b2, v2 = step_box("٢) سندات القبض")
        self.rec_info = QLabel("ارفع تقرير سندات القبض من النظام (PDF أو Excel). يُحسب السند بتاريخ الاستحقاق "
                               "(وليس تاريخ السند)، وفقط ما له رقم عميل في الحساب التحليلي، وتُستبعد التحويلات بين "
                               "الصناديق والبنوك.")
        self.rec_info.setWordWrap(True)
        v2.addWidget(self.rec_info)
        for text, fn in (("📥 رفع سندات قبض", self.upload_receipts), ("🧾 عرض السندات المرفوعة", self.show_receipts)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            v2.addWidget(b)
        per = QGridLayout()
        self.p_start = QDateEdit()
        self.p_end = QDateEdit()
        for d in (self.p_start, self.p_end):
            d.setCalendarPopup(True)
            d.setDisplayFormat("dd/MM/yyyy")
        self.p_start.setToolTip("أول يوم في فترة التحصيل لهذه الدورة (يُحفظ)")
        self.p_end.setToolTip("آخر يوم يُحسب للمرحلة المختارة — يتغير تلقائيًا مع المرحلة")
        per.addWidget(QLabel("الفترة من:"), 0, 0)
        per.addWidget(self.p_start, 0, 1)
        per.addWidget(QLabel("إلى:"), 0, 2)
        per.addWidget(self.p_end, 0, 3)
        v2.addLayout(per)
        self.p_start.dateChanged.connect(self._start_changed)
        self.p_end.dateChanged.connect(self._end_changed)
        v2.addStretch()
        b3, v3 = step_box("٣) الخطابات")
        row = QHBoxLayout()
        self.stage = QComboBox()
        for key, (lvl, name) in stages.STAGES.items():
            self.stage.addItem(name, key)
        self.stage.currentIndexChanged.connect(self._stage_changed)
        self.date = QDateEdit(QDate.currentDate())
        self.date.setCalendarPopup(True)
        self.date.setDisplayFormat("dd/MM/yyyy")
        row.addWidget(QLabel("المرحلة:"))
        row.addWidget(self.stage, 1)
        row.addWidget(QLabel("تاريخ الخطاب:"))
        row.addWidget(self.date)
        v3.addLayout(row)
        self.letter_info = QLabel()
        self.letter_info.setWordWrap(True)
        v3.addWidget(self.letter_info)
        grid = QGridLayout()
        for i, (text, fn) in enumerate((("🖨 إصدار خطابات المحددين", self.issue),
                                        ("📂 فتح فولدر الخطابات", self.open_letters),
                                        ("✉ إرسال الخطابات للمناديب", self.send),
                                        ("📊 تصدير الجدول Excel", self.export))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            grid.addWidget(b, i // 2, i % 2)
        v3.addLayout(grid)
        v3.addStretch()
        b4, v4 = step_box("٤) تحديث البيانات والمصادقة المباشرة")
        d_info = QLabel("لمن لم يطابق ولم يسدد النسبة: نموذج تحديث بيانات للحصول على إيميل العميل الرسمي موقعًا، ثم "
                        "إرسال الكشف للعميل مباشرة؛ عدم الرد خلال المهلة = مطابق.")
        d_info.setWordWrap(True)
        v4.addWidget(d_info)
        for text, fn in (("📋 عرض العملاء", lambda: self.view.setCurrentIndex(self.V_DIRECT)),
                         ("🖨 إصدار نموذج تحديث البيانات للمحددين", self.issue_update_forms),
                         ("📂 فتح فولدر نماذج التحديث (حسب المندوب)", self.open_forms_folder),
                         ("📧 إرسال المصادقة للعملاء المحددين مباشرة", self.send_direct)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            v4.addWidget(b)
        v4.addStretch()
        for b in (b1, b2, b3, b4):
            steps.addWidget(b, 1)
        if year_end:
            b2.hide()
            b3.hide()
        lay.addLayout(steps)

        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("بحث بالاسم أو الرقم...")
        self.search.textChanged.connect(self.fill)
        self.view = QComboBox()
        self.view.addItems(["كل العملاء المطلوب مطابقتهم", "المصادقة المباشرة وتحديث البيانات (لم يطابق بعد)"] if year_end
                           else ["المرشحون للمرحلة المختارة", "كل العملاء المطلوب مطابقتهم",
                                 "تحديث البيانات والمصادقة المباشرة (غير مطابق ولم يسدد)"])
        self.view.currentIndexChanged.connect(self.refresh)
        self.f_rep = QComboBox()
        self.f_rep.currentIndexChanged.connect(self.fill)
        bar.addWidget(self.search, 2)
        bar.addWidget(QLabel("عرض:"))
        bar.addWidget(self.view, 1)
        bar.addWidget(QLabel("المندوب:"))
        bar.addWidget(self.f_rep, 1)
        for text, val in (("تحديد الكل", True), ("إلغاء التحديد", False)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=None, v=val: self.check_all(v))
            bar.addWidget(b)
        lay.addLayout(bar)
        bar = QHBoxLayout()
        self.f_match = QComboBox()
        self.f_match.addItems(MATCH_FILTERS)
        self.f_reason = QComboBox()
        self.f_reason.setMinimumWidth(200)
        self.f_paid = QComboBox()
        self.f_paid.addItems(["الكل", "سدد", "لم يسدد"])
        self.f_pmin, self.f_pmax = QSpinBox(), QSpinBox()
        for sp, v in ((self.f_pmin, 0), (self.f_pmax, 1000)):
            sp.setRange(0, 1000)
            sp.setSuffix("%")
            sp.setValue(v)
            sp.valueChanged.connect(self.fill)
        for w_ in (self.f_match, self.f_reason, self.f_paid):
            w_.currentIndexChanged.connect(self.fill)
        self.f_side = QComboBox()
        self.f_side.addItems(["الكل", "رصيد مدين", "رصيد دائن (لصالح العميل) ⚠"])
        self.f_side.currentIndexChanged.connect(self.fill)
        for label, w_ in (("المطابقة:", self.f_match), ("سبب عدم المطابقة:", self.f_reason),
                          ("السداد:", self.f_paid), ("نسبة السداد من:", self.f_pmin), ("إلى:", self.f_pmax),
                          ("الرصيد:", self.f_side)):
            if year_end and w_ in (self.f_paid, self.f_pmin, self.f_pmax) or not year_end and w_ is self.f_side:
                continue                     # payment filters mean nothing here / the balance side only matters there
            bar.addWidget(QLabel(label))
            bar.addWidget(w_, 2 if w_ is self.f_reason else 0)
        b = QPushButton("مسح الفلاتر")
        b.clicked.connect(self.clear_filters)
        bar.addWidget(b)
        bar.addStretch()
        lay.addLayout(bar)
        self.summary = QLabel()
        self.summary.setStyleSheet(f"color:{NAVY}; font-weight:700;")
        lay.addWidget(self.summary)
        self.table = styled_table(COLS)
        self.table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.menu)
        self.table.cellDoubleClicked.connect(self._double)
        if year_end:
            for col in (5, 6, 7, 8, 12, 13):          # overdue, paid, %, balance after payment, letter, letter amount
                self.table.setColumnHidden(col, True)
        lay.addWidget(self.table, 1)
        from PySide6.QtGui import QKeySequence, QShortcut
        QShortcut(QKeySequence.Undo, self, activated=self._undo_key)
        self._undo_text()

    # ---------------------------------------------------------------- data
    def load(self):
        db = self.win.db
        cur = self.cycle["month"] if self.cycle else None
        self.cycle_box.blockSignals(True)
        self.cycle_box.clear()
        for c in db.cycles(self.kind):
            self.cycle_box.addItem(f"دورة {month_label(c['month'])}" if not self.year_end else month_label(c["month"]),
                                   c["month"])
        if cur:
            self.cycle_box.setCurrentIndex(max(0, self.cycle_box.findData(cur)))
        self.cycle_box.blockSignals(False)
        self._cycle_changed()

    def _cycle_changed(self):
        m = self.cycle_box.currentData()
        self.cycle = self.win.db.cycle(m) if m else None
        if self.cycle and not self.year_end:
            # suggest the stage that is due today
            lvl = max((c["level"] or 0) for c in self.win.db.cycle_customers(self.cycle["id"], True)) \
                if self.win.db.cycle_customers(self.cycle["id"], True) else 0
            self.stage.blockSignals(True)
            self.stage.setCurrentIndex(min(lvl, 2))
            self.stage.blockSignals(False)
            self._set_period()
        self.refresh()

    def stage_key(self):
        return self.stage.currentData()

    # ---------------------------------------------------------------- receipts period
    def period(self):
        return self.p_start.date().toString("yyyy-MM-dd"), self.p_end.date().toString("yyyy-MM-dd")

    def _set_period(self):
        """Start from the cycle, end from the selected stage; recompute paid for that period."""
        if not self.cycle:
            return
        db = self.win.db
        for w in (self.p_start, self.p_end):
            w.blockSignals(True)
        self.p_start.setDate(QDate.fromString(stages.cycle_start(db, self.cycle), "yyyy-MM-dd"))
        self.p_end.setDate(QDate.fromString(stages.stage_end(db, self.cycle, self.stage_key()), "yyyy-MM-dd"))
        for w in (self.p_start, self.p_end):
            w.blockSignals(False)
        stages.recompute_paid(db, self.cycle, *self.period())

    def _stage_changed(self):
        self._set_period()
        self.refresh()

    def _start_changed(self):
        if self.cycle and self.win.can_edit(silent=True):
            self.win.db.set_cycle_start(self.cycle["id"], self.p_start.date().toString("yyyy-MM-dd"))
            self._set_period()
            self.refresh()

    def _end_changed(self):
        if self.cycle:
            stages.recompute_paid(self.win.db, self.cycle, *self.period())
            self.refresh()

    def refresh(self):
        db = self.win.db
        self.packages = []
        if not self.cycle:
            self.rows = []
            self.alert.setText("")
            self.letter_info.setText("ابدأ الدورة من شاشة «دورة المطابقات الشهرية».")
            self.fill()
            return
        accepted = direct.apply_silent_acceptance(db, self.cycle)
        if accepted:
            info(self, f"اعتُبر {len(accepted)} عميل مطابقًا لعدم الرد على المصادقة المباشرة خلال "
                       f"{int(db.setting_num('confirm_days'))} أيام:\n" +
                 "\n".join(f"{c} — {n}" for c, n in accepted[:20]))
        key = self.stage_key()
        if self.view.currentIndex() == self.V_DIRECT:
            self.rows = []
            for c in direct.candidates(db, self.cycle):
                r = dict(c)
                # a data update form is only a way to get the customer's e-mail: with an e-mail he is ready to send to
                ready = (bool(c["email"]) if self.year_end else not c["upd_serial"]) \
                    and not c["direct_sent"] and c["matched"] is None
                r.update(eligible=ready, kind="", amount=stages.remaining(c, db.setting("letter_amount")),
                         reason=c["state"] + ("" if c["email"] else " — لا يوجد إيميل للعميل"))
                self.rows.append(r)
        elif self.view.currentIndex() == self.V_CAND:
            self.rows = stages.candidates(db, self.cycle, key)
            for r in self.rows:
                k = self.kind_override.get((self.cycle["id"], r["code"]))
                if k and SWITCH.get(r["kind"]) == k:
                    r["kind"] = k
                    r["reason"] = (r["reason"] + "، نوع الخطاب مختار يدويًا").strip("، ")
        else:
            thr = stages.threshold(db, key)
            self.rows = []
            masters = db.customers()
            for c in db.cycle_customers(self.cycle["id"], required_only=True):
                r = dict(c)
                r.update(eligible=False, kind="", amount=stages.remaining(c, db.setting("letter_amount")),
                         reason=(c["warning"] if self.year_end else c["exclude_reason"] or c["carried"] or ""),
                         has_pn=masters.get(c["code"], {}).get("has_pn"))
                if (c["pct"] or 0) >= thr:
                    r["reason"] = (r["reason"] + " خرج من الدورة (سدد النسبة)").strip()
                self.rows.append(r)
        reps = sorted({r["rep_name"] for r in self.rows if r["rep_name"]})
        cur = self.f_rep.currentText()
        self.f_rep.blockSignals(True)
        self.f_rep.clear()
        self.f_rep.addItem("الكل")
        self.f_rep.addItems(reps)
        self.f_rep.setCurrentIndex(max(0, self.f_rep.findText(cur)))
        self.f_rep.blockSignals(False)
        reasons = sorted({unmatched_reason(r) for r in self.rows if unmatched_reason(r)})
        cur = self.f_reason.currentText()
        self.f_reason.blockSignals(True)
        self.f_reason.clear()
        self.f_reason.addItem("الكل")
        self.f_reason.addItems(reasons)
        self.f_reason.setCurrentIndex(max(0, self.f_reason.findText(cur)))
        self.f_reason.blockSignals(False)
        if self.year_end:
            credit = [r for r in db.cycle_customers(self.cycle["id"], True) if (r["balance"] or 0) < 0]
            self.alert.setText(f"⚠ أرصدة دائنة (لصالح العميل): {len(credit)} عميل — راجعها من فلتر «الرصيد»"
                               if credit else "")
            self.fill()
            return
        stop = stages.stop_sale(db, self.cycle)
        late = stages.late_instalments(db)
        self.alert.setText("   ".join(x for x in (
            f"⛔ إيقاف بيع: {len(stop)} عميل" if stop else "",
            f"⏰ أقساط تفاوض متأخرة: {len(late)}" if late else "") if x))
        eligible = [r for r in self.rows if r["eligible"]]
        lvl, name = stages.STAGES[key]
        self.letter_info.setText(
            f"{name}: {len(eligible)} عميل مرشح بمبلغ {money(sum(r['amount'] for r in eligible))}. "
            f"نسبة الإعفاء في هذه المرحلة: {stages.threshold(db, key) * 100:.0f}% من المتأخر يوم 1." if self.view.currentIndex() == self.V_CAND
            else "عرض كل العملاء — اختر «المرشحون» لإصدار الخطابات." if self.view.currentIndex() == self.V_ALL
            else f"{len(self.rows)} عميل غير مطابق ولم يسدد. المحدد تلقائيًا: من لم يصدر له نموذج بعد. "
                 "لإرسال المصادقة مباشرة حدد العملاء اللي عندهم إيميل في بطاقة العميل.")
        self.fill()

    def clear_filters(self):
        for w_ in (self.f_match, self.f_reason, self.f_paid, self.f_side):
            w_.blockSignals(True)
            w_.setCurrentIndex(0)
            w_.blockSignals(False)
        self.f_pmin.blockSignals(True)
        self.f_pmin.setValue(0)
        self.f_pmin.blockSignals(False)
        self.f_pmax.setValue(1000)
        self.fill()

    def visible_rows(self):
        s = self.search.text().strip()
        rep = self.f_rep.currentText()
        mt, reason, paid = self.f_match.currentText(), self.f_reason.currentText(), self.f_paid.currentText()
        lo, hi = self.f_pmin.value() / 100, self.f_pmax.value() / 100
        out = []
        for r in self.rows:
            if s and s not in r["code"] and s not in (r["name"] or ""):
                continue
            if rep and rep != "الكل" and r["rep_name"] != rep:
                continue
            if mt not in ("", "الكل") and match_text(r) != mt:
                continue
            if reason not in ("", "الكل") and unmatched_reason(r) != reason:
                continue
            if paid == "سدد" and (r["paid"] or 0) <= 0.005 or paid == "لم يسدد" and (r["paid"] or 0) > 0.005:
                continue
            pct = round(r["pct"] or 0, 4)
            if not self.year_end and (pct < lo - 1e-9 or (hi < 10 and pct > hi + 1e-9)):
                continue
            side = self.f_side.currentIndex() if self.year_end else 0
            if side and (side == 1) != (stages.balance_of(r) > 0):
                continue
            out.append(r)
        return out

    def fill(self):
        rows = self.visible_rows()
        t = self.table
        t.blockSignals(True)
        t.setRowCount(len(rows))
        candidates_view = self.view.currentIndex() == self.V_CAND
        checkable = self.view.currentIndex() in (self.V_CAND, self.V_DIRECT)
        for i, r in enumerate(rows):
            chk = QTableWidgetItem()
            if checkable:
                chk.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
                chk.setCheckState(Qt.Checked if r["eligible"] else Qt.Unchecked)
            else:
                chk.setFlags(Qt.ItemIsEnabled)
            t.setItem(i, 0, chk)
            t.setItem(i, 1, ro(r["code"]))
            t.setItem(i, 2, ro(r["name"]))
            t.setItem(i, 3, ro(r["rep_name"]))
            bal = ro(money(stages.balance_of(r)), True)
            if r.get("stmt_balance") is None:
                bal.setToolTip("لم يُقرأ رصيد من كشف العميل — المعروض رصيد تقرير الأعمار")
            if self.year_end and stages.balance_of(r) < 0:
                color_item(bal, "#b42318")
                bal.setToolTip("رصيد دائن (لصالح العميل) — راجعه قبل الإرسال")
            t.setItem(i, 4, bal)
            t.setItem(i, 5, ro(money(r["overdue"]), True))
            t.setItem(i, 6, ro(money(r["paid"] or 0), True))
            it = ro(pct_text(r["pct"]), True)
            color_item(it, "#067647" if (r["pct"] or 0) >= stages.threshold(self.win.db, self.stage_key()) else "#b42318")
            t.setItem(i, 7, it)
            t.setItem(i, 8, ro(money(stages.balance_after(r)), True))
            mt = ro({1: "✔ مطابق", 0: "✖ غير مطابق"}.get(r["matched"], "لم يرد" if (r.get("match_reason") or "")
                                                            .startswith("لم يرد") else "—")
                    + (" 📎" if r.get("signed") else ""))
            if r.get("signed"):
                mt.setToolTip("ضغطتين لفتح الكشف الموقع")
            t.setItem(i, C_MATCH, mt)
            mr = ro(unmatched_reason(r))
            if r["matched"] == 0:
                color_item(mr, "#b42318")
            t.setItem(i, C_MREASON, mr)
            it = ro(r["status"])
            color_item(it, STATUS_COLORS.get(r["status"], "#344054"))
            t.setItem(i, 11, it)
            t.setItem(i, 12, ro(stages.KIND_NAMES.get(r["kind"], "") + (f" ({r['kind'][:4]})" if r["kind"] else "")))
            amt = QTableWidgetItem(f"{r['amount']:.2f}")
            amt.setTextAlignment(Qt.AlignAbsolute | Qt.AlignRight | Qt.AlignVCenter)
            if not candidates_view:
                amt.setFlags(amt.flags() & ~Qt.ItemIsEditable)
            amt.setToolTip("اضغط مرتين لتعديل مبلغ الخطاب")
            t.setItem(i, C_AMOUNT, amt)
            t.setItem(i, 14, ro(r["reason"]))
            if not r["eligible"] and candidates_view:
                for c in range(t.columnCount()):
                    if t.item(i, c):
                        t.item(i, c).setBackground(QColor("#f2f4f7"))
        t.blockSignals(False)
        t.resizeColumnsToContents()
        t.setColumnWidth(2, min(t.columnWidth(2), 280))
        t.setColumnWidth(C_MREASON, min(t.columnWidth(C_MREASON), 260))
        total_paid = sum(r["paid"] or 0 for r in rows)
        total_over = sum(r["overdue"] or 0 for r in rows)
        total_bal = sum(stages.balance_of(r) for r in rows)
        if self.year_end:
            by = {"مطابق": 0, "غير مطابق": 0, "لم يرد": 0, "لم يرجع بعد": 0}
            for r in rows:
                by[match_text(r)] += 1
            credit = [r for r in rows if stages.balance_of(r) < 0]
            self.summary.setText(f"المعروض: {len(rows)} عميل   |   الرصيد: {money(total_bal)}   |   مطابق: {by['مطابق']}   |   "
                                 f"غير مطابق: {by['غير مطابق']}   |   لم يرد: {by['لم يرد']}   |   لم يرجع بعد: "
                                 f"{by['لم يرجع بعد']}   |   أرصدة دائنة: {len(credit)}")
            return
        self.summary.setText(f"المعروض: {len(rows)} عميل   |   الرصيد: {money(total_bal)}   |   المتأخر يوم 1: "
                             f"{money(total_over)}   |   المسدد: {money(total_paid)} "
                             f"({pct_text(total_paid / total_over if total_over else 0)})   |   الرصيد بعد السداد: "
                             f"{money(total_bal - total_paid)}")

    def _row_at(self, i):
        code = self.table.item(i, 1).text()
        return next(r for r in self.rows if r["code"] == code)

    def _double(self, row, col):
        if col == C_MATCH and self._row_at(row).get("signed"):
            self.open_signed(self._row_at(row))
            return
        if col != C_AMOUNT or self.view.currentIndex() != self.V_CAND:
            self.win.open_customer(self.table.item(row, 1).text())
            self.refresh()

    def check_all(self, value):
        for i in range(self.table.rowCount()):
            it = self.table.item(i, 0)
            if it.flags() & Qt.ItemIsUserCheckable:
                it.setCheckState(Qt.Checked if value else Qt.Unchecked)

    def selected_items(self):
        out = []
        for i in range(self.table.rowCount()):
            if self.table.item(i, 0).checkState() == Qt.Checked:
                r = self._row_at(i)
                try:
                    amount = float(self.table.item(i, C_AMOUNT).text().replace(",", ""))
                except ValueError:
                    amount = r["amount"]
                out.append({"code": r["code"], "kind": r["kind"], "amount": amount, "name": r["name"],
                            "eligible": r["eligible"]})
        return out

    # ---------------------------------------------------------------- context menu
    def menu(self, pos):
        idx = self.table.indexAt(pos)
        if not idx.isValid() or not self.cycle:
            return
        r = self._row_at(idx.row())
        m = QMenu(self)
        acts = [("✔ مطابق", lambda: self._match(r, 1)), ("✖ غير مطابق (مع السبب)", lambda: self._match(r, 0)),
                ("📎 إرفاق كشف موقع لهذا العميل", lambda: self._attach_one(r))]
        if r["matched"] is not None or r.get("signed"):
            acts.append(("↩ إلغاء المطابقة (يرجع «لم يرجع بعد»)", lambda: self._clear_match(r)))
        acts.append(("📎 إرفاق نموذج تحديث البيانات الموقع من العميل", lambda: self._attach_form(r)))
        if r.get("upd_signed"):
            acts.append(("📄 فتح نموذج تحديث البيانات الموقع", lambda: open_signed_form(self, self.win, r["code"])))
        if r.get("upd_serial"):
            acts.append((f"📄 فتح نموذج تحديث البيانات {r['upd_serial']}", lambda: self.open_form(r)))
        if r.get("signed"):
            acts.append(("📄 فتح الكشف الموقع (المطابقة)", lambda: self.open_signed(r)))

        if self.year_end:
            acts.append(None)
            if r["excluded"]:
                acts.append(("↩ إلغاء الاستبعاد", lambda: self._include(r)))
            else:
                acts.append(("🚫 استبعاد من هذه الدورة (مع سبب)", lambda: self._exclude(r)))
            acts += [None, ("👤 فتح بطاقة العميل", lambda: (self.win.open_customer(r["code"]), self.refresh()))]
        else:
            if r["matched"] == 1:
                if r.get("stop_letters"):
                    acts.append(("▶ استكمال مراحل الخطابات لهذا العميل المطابق", lambda: self._stop(r, False)))
                else:
                    acts.append(("⏸ عدم استكمال الخطابات لهذا العميل المطابق (حتى لو لم يسدد)",
                                 lambda: self._stop(r, True)))
            acts.append(None)
            if r["excluded"]:
                acts.append(("↩ إلغاء الاستبعاد", lambda: self._include(r)))
            else:
                acts.append(("🚫 استبعاد من الإجراءات هذه الدورة (مع سبب)", lambda: self._exclude(r)))
                acts.append(("⛔ استثناء دائم (لا يدخل أي دورة)", lambda: self._exclude(r, permanent=True)))
            if self.view.currentIndex() == self.V_CAND and r["kind"] in SWITCH:
                other = SWITCH[r["kind"]]
                acts.append((f"🔁 تغيير نوع الخطاب إلى: {stages.KIND_NAMES[other]} ({other[:4]})",
                             lambda: self._switch(r, other)))
            acts += [("🤝 بدء تفاوض (اتفاقية 1002)", lambda: self.negotiate(r)), None,
                     ("👤 فتح بطاقة العميل", lambda: (self.win.open_customer(r["code"]), self.refresh()))]
        for a in acts:
            if a is None:
                m.addSeparator()
            else:
                m.addAction(a[0]).triggered.connect(a[1])
        m.addSeparator()
        table_copy_actions(self.table, m)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def _match(self, r, value):
        if not self.win.can_edit():
            return
        note = ""
        if value == 0:
            note, ok = QInputDialog.getText(self, "غير مطابق", f"سبب عدم المطابقة — {r['name']}:")
            if not ok:
                return
        self._remember(f"{'مطابق' if value == 1 else 'غير مطابق'} — {r['name']}", [r["code"]])
        stages.set_matched(self.win.db, self.cycle, r["code"], value, note.strip())
        self.refresh()

    # ---------------------------------------------------------------- undo matching
    def _remember(self, text, codes=None):
        db = self.win.db
        if codes is None:
            codes = [c["code"] for c in db.cycle_customers(self.cycle["id"])]
        self.undo_stack.append((text, self.cycle["id"], stages.match_snapshot(db, self.cycle, codes)))
        del self.undo_stack[:-20]
        self._undo_text()

    def _undo_text(self):
        last = self.undo_stack[-1][0] if self.undo_stack else ""
        self.undo_btn.setEnabled(bool(last))
        self.undo_btn.setToolTip(f"تراجع عن: {last}" if last else "لا توجد عملية مطابقة للتراجع عنها")

    def _undo_key(self):
        w = QApplication.focusWidget()
        if isinstance(w, QLineEdit):        # Ctrl+Z inside a text box undoes the typing, not a matching
            w.undo()
            return
        self.undo_match()

    def undo_match(self):
        if not self.undo_stack or not self.win.can_edit():
            return
        text, cid, snap = self.undo_stack[-1]
        if not self.cycle or cid != self.cycle["id"]:
            warn(self, "آخر عملية كانت في دورة أخرى — اختر تلك الدورة أولًا.")
            return
        changed = [o for o in snap if any(o[f] != (self.win.db.cycle_customer(cid, o["code"]) or {}).get(f)
                                          for f in stages.MATCH_FIELDS)]
        if not ask(self, f"التراجع عن: {text}؟\nيرجع {len(changed)} عميل كما كانوا قبلها"
                         + (" (وتُحذف الكشوف الموقعة اللي انرفعت فيها)." if any(
                             (self.win.db.cycle_customer(cid, o["code"]) or {}).get("signed") != o["signed"]
                             for o in changed) else ".")):
            return
        self.undo_stack.pop()
        stages.restore_match(self.win.db, self.win.folder, self.cycle, changed)
        self._undo_text()
        self.refresh()

    def _clear_match(self, r):
        if not self.win.can_edit():
            return
        remove = False
        if r.get("signed"):
            box = QMessageBox(QMessageBox.Question, "إلغاء المطابقة",
                              f"إلغاء المطابقة لـ {r['name']} ورجوعه «لم يرجع بعد».\nالكشف الموقع المرفق:",
                              parent=self)
            keep = box.addButton("أبقِه في المرفقات", QMessageBox.NoRole)
            drop = box.addButton("احذفه (مرفق بالغلط)", QMessageBox.YesRole)
            box.addButton("إلغاء", QMessageBox.RejectRole)
            box.exec()
            if box.clickedButton() not in (keep, drop):
                return
            remove = box.clickedButton() is drop
        elif not ask(self, f"إلغاء المطابقة لـ {r['name']} ورجوعه «لم يرجع بعد»؟"):
            return
        self._remember(f"إلغاء المطابقة — {r['name']}", [r["code"]])
        if remove:      # an undo can't bring a deleted file back
            self.undo_stack.pop()
            self._undo_text()
        stages.clear_match(self.win.db, self.win.folder, self.cycle, r["code"], remove)
        self.refresh()

    # ---------------------------------------------------------------- data update forms: files
    def open_forms_folder(self):
        if self.cycle:
            QDesktopServices.openUrl(QUrl.fromLocalFile(direct.forms_dir(self.win.folder, self.cycle)))

    def open_form(self, r):
        l = next((x for x in self.win.db.letters(code=r["code"]) if x["serial"] == r.get("upd_serial")), None)
        p = os.path.join(self.win.folder.path, l["pdf"]) if l and l["pdf"] else ""
        if not p or not os.path.exists(p):
            warn(self, "ملف النموذج غير موجود (ربما لم تكتمل مزامنة الدرايف).")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def _attach_form(self, r):
        """The data update form the customer signed and returned (like attaching a signed statement)."""
        if attach_signed_form(self, self.win, r["code"], r["name"], self.cycle):
            self.refresh()

    def _stop(self, r, stop):
        if not self.win.can_edit():
            return
        reason = ""
        if stop:
            reason, ok = QInputDialog.getText(self, "عدم استكمال الخطابات", f"السبب (اختياري) — {r['name']}:")
            if not ok:
                return
        stages.set_stop_letters(self.win.db, self.cycle, r["code"], stop, reason.strip())
        self.refresh()

    # ---------------------------------------------------------------- data update & direct confirmation
    def _checked_codes(self):
        return [self._row_at(i)["code"] for i in range(self.table.rowCount())
                if self.table.item(i, 0).checkState() == Qt.Checked]

    def issue_update_forms(self):
        if not self.win.can_edit() or not self.cycle:
            return
        if self.view.currentIndex() != self.V_DIRECT:
            self.view.setCurrentIndex(self.V_DIRECT)
            info(self, "حدد العملاء من القائمة ثم اضغط الإصدار مرة ثانية.")
            return
        codes = self._checked_codes()
        if not codes:
            warn(self, "حدد العملاء أولًا.")
            return
        if not ask(self, f"إصدار نموذج تحديث البيانات لـ {len(codes)} عميل؟"):
            return
        try:
            with Progress(self, "إصدار نماذج تحديث البيانات") as bar:
                pk = direct.issue_forms(self.win.db, self.win.folder, self.cycle, codes,
                                        self.date.date().toString("yyyy-MM-dd"), bar)
                bar(len(codes), len(codes), "تجهيز ملف لكل مندوب")
        except Exception as e:  # noqa: BLE001
            self.refresh()
            error(self, f"تعذر إصدار النماذج:\n{type(e).__name__}: {e}\n\nلو الرسالة فيها «Permission denied» "
                        "فغالبًا ملف PDF من نفس اليوم مفتوح — اقفله وأعد المحاولة.")
            return
        self.packages = pk
        self.refresh()
        self.packages = pk     # refresh() clears them; keep them for «إرسال الخطابات للمناديب»
        info(self, f"صدر {sum(len(p['letters']) for p in pk)} نموذج في {len(pk)} ملف مضغوط (ملف لكل مندوب).\n"
                   "تقدر ترسلها للمناديب من زر «✉ إرسال الخطابات للمناديب»، أو تفتح فولدر الخطابات.\n"
                   "بعد ما يرجع النموذج موقعًا: أرفقه في بطاقة العميل (المرفقات) واكتب إيميله الرسمي.")

    def send_direct(self):
        if not self.win.can_edit() or not self.cycle:
            return
        if self.view.currentIndex() != self.V_DIRECT:
            self.view.setCurrentIndex(self.V_DIRECT)
            info(self, "حدد العملاء اللي عندهم إيميل ثم اضغط الإرسال مرة ثانية.")
            return
        codes = self._checked_codes()
        if not codes:
            warn(self, "حدد العملاء أولًا.")
            return
        cfg = self.win.mail_config()
        if not cfg:
            warn(self, "اضبط إعدادات الإيميل أولًا من شاشة الإعدادات.")
            return
        mails, problems = direct.mails(self.win.db, self.win.folder, self.cycle, codes)
        if problems:
            warn(self, "لن يُرسل لهؤلاء:\n" + "\n".join(problems[:25]))
        if not mails:
            return
        dlg = MailPreviewDialog(self, mails, cfg.get("cc", ""), "مراجعة إيميلات المصادقة المباشرة قبل الإرسال")
        if dlg.exec() != QDialog.Accepted:
            return
        chosen = dlg.selected()
        try:
            with Progress(self, "إرسال المصادقة للعملاء") as bar:
                bar.step(0, "الاتصال بخادم الإيميل")
                results = mailer.send_all(cfg, [(m["to"], m["subject"], m["body"], m["files"]) for m in chosen],
                                          lambda d, t: bar(d, t, "إيميل مرسل"))
        except Exception as e:  # noqa: BLE001
            error(self, f"تعذر الاتصال بخادم الإيميل:\n{e}")
            return
        for m, (to, ok, _err) in zip(chosen, results):
            if ok:
                direct.mark_sent(self.win.db, self.cycle, m["code"], to)
        self.refresh()
        info(self, "\n".join(f"{'✔' if r[1] else '✖'} {r[0]}" + ("" if r[1] else f" — {r[2]}") for r in results)
             + f"\n\nمن لا يرد خلال {int(self.win.db.setting_num('confirm_days'))} أيام يُعتبر مطابقًا تلقائيًا.")

    def upload_rep_sheet(self):
        if not self.win.can_edit() or not self.cycle:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "ملفات حالة المطابقة من المناديب",
                                                QSettings().value("last_dir", os.path.expanduser("~")), "Excel (*.xlsx)")
        if not paths:
            return
        from .. import day1
        self._remember(f"ملف حالة المطابقة من المندوب ({len(paths)} ملف)")
        total, unknown, invalid, failed = 0, [], [], []
        with Progress(self, "رفع ملفات حالة المطابقة") as bar:
            for i, p in enumerate(paths):
                bar(i, len(paths), os.path.basename(p))
                try:
                    entries = day1.read_rep_sheet(p)
                except Exception as e:  # noqa: BLE001
                    failed.append(f"{os.path.basename(p)}: {e}")
                    continue
                a, u, bad = day1.apply_rep_sheet(self.win.db, self.cycle, entries)
                total, unknown, invalid = total + a, unknown + u, invalid + bad
            bar(len(paths), len(paths))
        if failed:
            error(self, "تعذر قراءة:\n" + "\n".join(failed))
        self.refresh()
        msg = f"تم تحديث حالة المطابقة لـ {total} عميل."
        if unknown:
            msg += f"\n⚠ {len(unknown)} رقم عميل غير موجود في الدورة: " + "، ".join(unknown[:10])
        if invalid:
            msg += "\n⚠ حالة غير معروفة (المسموح: مطابق / غير مطابق / لم يرد): " + "، ".join(invalid[:10])
        info(self, msg)

    def _attach_one(self, r):
        if not self.win.can_edit():
            return
        path, _ = QFileDialog.getOpenFileName(self, f"الكشف الموقع — {r['name']}",
                                              QSettings().value("last_dir", os.path.expanduser("~")),
                                              "PDF / صور (*.pdf *.jpg *.jpeg *.png)")
        if path:
            self._remember(f"إرفاق كشف موقع — {r['name']}", [r["code"]])
            stages.attach_signed_to(self.win.db, self.win.folder, self.cycle, r["code"], path)
            self.refresh()

    def _exclude(self, r, permanent=False):
        if not self.win.can_edit():
            return
        title = "استثناء دائم" if permanent else "استبعاد من الإجراءات"
        reason, ok = QInputDialog.getText(self, title, f"سبب {title} — {r['name']}:")
        if ok and reason.strip():
            if permanent:
                db = self.win.db
                c = db.customer(r["code"])
                c.update(perm_exclude=1, perm_reason=reason.strip())
                db.save_customer(c)
                db.log("استثناء دائم", reason.strip(), code=r["code"])
            stages.exclude(self.win.db, self.cycle, r["code"], ("استثناء دائم: " if permanent else "") + reason.strip())
            self.refresh()
        elif ok:
            warn(self, "لازم تكتب السبب.")

    def _switch(self, r, kind):
        self.kind_override[(self.cycle["id"], r["code"])] = kind
        self.refresh()

    def _include(self, r):
        if self.win.can_edit():
            stages.include(self.win.db, self.cycle, r["code"])
            self.refresh()

    def negotiate(self, r):
        if not self.win.can_edit():
            return
        dlg = NegotiationDialog(self, r["name"], stages.remaining(r, self.win.db.setting("letter_amount")))
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            pdf = stages.start_negotiation(self.win.db, self.win.folder, self.cycle, r["code"], dlg.data())
        except Exception as e:  # noqa: BLE001
            error(self, f"تعذر إصدار الاتفاقية:\n{e}")
            return
        self.refresh()
        QDesktopServices.openUrl(QUrl.fromLocalFile(pdf))

    # ---------------------------------------------------------------- step 1
    def upload_signed(self):
        if not self.win.can_edit() or not self.cycle:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "الكشوف الموقعة", QSettings().value("last_dir", os.path.expanduser("~")),
                                                "PDF / صور (*.pdf *.jpg *.jpeg *.png)")
        if not paths:
            return
        QSettings().setValue("last_dir", os.path.dirname(paths[0]))
        self._remember(f"رفع {len(paths)} كشف موقع")
        with Progress(self, "رفع الكشوف الموقعة") as bar:
            matched, unknown = stages.attach_signed(self.win.db, self.win.folder, self.cycle, paths, bar)
            bar(len(paths), len(paths))
        self.refresh()
        msg = f"تم تسجيل {len(matched)} عميل «مطابق»."
        if unknown:
            msg += (f"\n\n{len(unknown)} ملف بدون رقم عميل معروف في اسمه (أرفقها من كليك يمين على العميل):\n"
                    + "\n".join(unknown[:15]))
        info(self, msg)

    # ---------------------------------------------------------------- step 2
    def upload_receipts(self):
        if not self.win.can_edit() or not self.cycle:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "سندات القبض", QSettings().value("last_dir", os.path.expanduser("~")),
                                                "PDF / Excel (*.pdf *.xlsx *.xlsm *.csv)")
        if not paths:
            return
        QSettings().setValue("last_dir", os.path.dirname(paths[0]))
        db = self.win.db
        known = set(db.customers())
        lines = []
        for n, p in enumerate(paths, 1):
            try:
                if p.lower().endswith(".pdf"):
                    with Progress(self, f"قراءة سندات القبض — ملف {n} من {len(paths)}: {os.path.basename(p)}") as bar:
                        recs, excluded = receipts.read_pdf(p, known, bar)
                else:
                    recs, excluded = self._read_excel(p, known)
                    if recs is None:
                        continue
            except Exception as e:  # noqa: BLE001
                lines.append(f"⛔ {os.path.basename(p)}: تعذر القراءة ({e})")
                continue
            start, end = self.period()
            res = stages.add_receipts(db, self.win.folder, self.cycle, recs, p, start, end)
            if res["before"] or res["after"]:
                lines.append(f"📅 الفترة المقبولة (بتاريخ الاستحقاق) {self.p_start.date().toString('dd/MM/yyyy')} — "
                             f"{self.p_end.date().toString('dd/MM/yyyy')}: "
                             + (f"رُفض {res['before']} سند قبل بداية الدورة. " if res["before"] else "")
                             + (f"رُفض {res['after']} سند بعد نهاية المرحلة — ارفعها مع المرحلة القادمة."
                                if res["after"] else ""))
            lines.append(f"🧾 {os.path.basename(p)}: {res['count']} سند عميل في الفترة ({res['added']} جديد"
                         + (f"، {res['duplicates']} مكرر لم يُحسب مرتين" if res["duplicates"] else "") + ")، "
                         f"استُبعد {excluded} سطر تحويلات داخلية. المحسوب للعملاء المطلوبين: {money(res['total'])}")
            if res["outside"]:
                lines.append(f"   ℹ {len(res['outside'])} عميل سدد وليس عليه مطابقة هذه الدورة.")
        self.refresh()
        info(self, "\n".join(lines))

    def _read_excel(self, path, known):
        from ..aging import read_table
        db = self.win.db
        with Progress(self, "قراءة سندات القبض") as bar:
            bar.step(10, os.path.basename(path))
            rows = read_table(path)
            bar.step(100, f"{len(rows)} سطر")
        saved = db.column_map("receipts")
        first, mapping = receipts.guess_columns(rows)
        if saved:
            g_first, g_map = first, mapping
            first, mapping = saved["first"], {k: int(v) for k, v in saved["mapping"].items()}
            if "due" not in mapping and "due" in g_map and g_first == first and g_map["due"] not in mapping.values():
                mapping["due"] = g_map["due"]     # older saved settings had no due-date column
                db.save_column_map("receipts", {"mapping": mapping, "first": first})
        if not saved or "code" not in mapping or "amount" not in mapping:
            dlg = ColumnMapDialog(self, rows, receipts.ROLES, receipts.ROLE_LABELS, first, mapping,
                                  "حدد عمود رقم العميل (الحساب التحليلي) والمبلغ على الأقل، وتاريخ الاستحقاق (يُحسب به "
                                  "السداد؛ لو ما حددته يُستخدم تاريخ السند). يُحفظ الإعداد للمرات القادمة.")
            if dlg.exec() != QDialog.Accepted:
                return None, 0
            mapping, first = dlg.mapping(), dlg.first_row()
            if "code" not in mapping or "amount" not in mapping:
                warn(self, "لازم تحدد عمود رقم العميل وعمود المبلغ.")
                return None, 0
            db.save_column_map("receipts", {"mapping": mapping, "first": first})
        return receipts.read_rows(rows, first, mapping, known)

    def show_receipts(self):
        if not self.cycle:
            return
        db = self.win.db
        recs = db.receipts(self.cycle["id"])
        dlg = QDialog(self)
        dlg.setWindowTitle(f"سندات القبض — دورة {month_label(self.cycle['month'])}")
        dlg.resize(1000, 600)
        v = QVBoxLayout(dlg)
        t = styled_table(["رقم السند", "تاريخ الاستحقاق (المحسوب)", "تاريخ السند", "رقم العميل", "الاسم", "الحساب",
                          "المبلغ", "الملف"])
        t.setRowCount(len(recs))
        for i, r in enumerate(recs):
            for c, val in enumerate((r["voucher"], r["date"], r.get("voucher_date") or "", r["code"], r["name"],
                                     r["account"])):
                t.setItem(i, c, ro(val))
            t.setItem(i, 6, ro(money(r["amount"]), True))
            t.setItem(i, 7, ro(os.path.basename(r["source"] or "")))
        t.resizeColumnsToContents()
        v.addWidget(QLabel(f"{len(recs)} سند — الإجمالي {money(sum(r['amount'] for r in recs))}"))
        v.addWidget(t, 1)
        files = sorted({r["source"] for r in recs if r["source"]})
        if files:
            bar = QHBoxLayout()
            cb = QComboBox()
            for f in files:
                cb.addItem(os.path.basename(f), f)
            b = QPushButton("🗑 حذف سندات هذا الملف")

            def remove():
                if self.win.can_edit() and ask(dlg, f"حذف كل سندات الملف {cb.currentText()} من الدورة؟"):
                    db.delete_receipts(self.cycle["id"], cb.currentData())
                    db.log("حذف سندات قبض", cb.currentText(), cycle_id=self.cycle["id"])
                    stages.recompute_paid(db, self.cycle, *self.period())
                    dlg.accept()
                    self.refresh()
            b.clicked.connect(remove)
            bar.addWidget(QLabel("ملف:"))
            bar.addWidget(cb, 1)
            bar.addWidget(b)
            v.addLayout(bar)
        dlg.exec()

    # ---------------------------------------------------------------- step 3
    def issue(self):
        if not self.win.can_edit() or not self.cycle:
            return
        if self.view.currentIndex() != self.V_CAND:
            warn(self, "اختر عرض «المرشحون للمرحلة المختارة» أولًا.")
            return
        items = self.selected_items()
        if not items:
            warn(self, "حدد العملاء المطلوب إصدار خطابات لهم.")
            return
        forced = [i for i in items if not i["eligible"]]
        msg = f"إصدار {len(items)} خطاب ({self.stage.currentText()}) بتاريخ {self.date.date().toString('dd/MM/yyyy')}؟"
        if forced:
            msg += f"\n\n⚠ منهم {len(forced)} عميل غير مرشح (سدد/مستبعد/تفاوض) وحددته يدويًا."
        if not ask(self, msg):
            return
        db = self.win.db
        if not db.setting("contact_mobile") and not ask(self, "جوال/إيميل التواصل في الخطابات فاضي (من شاشة النماذج). "
                                                              "تكمل بدونها؟"):
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        bar = Progress(self, "إصدار الخطابات")
        try:
            self.packages = stages.issue(db, self.win.folder, self.cycle, items,
                                         self.date.date().toString("yyyy-MM-dd"), self.stage_key(), bar)
        except Exception as e:  # noqa: BLE001
            bar.close()
            QApplication.restoreOverrideCursor()
            error(self, f"تعذر إصدار الخطابات:\n{e}")
            self.refresh()
            return
        bar.close()
        QApplication.restoreOverrideCursor()
        packages = self.packages
        self.refresh()
        self.packages = packages
        info(self, "تم إصدار الخطابات:\n" + "\n".join(
            f"• {p['rep']}: {len(p['letters'])} خطاب" + (f" ← {p['email']}" if p["email"] else " (بدون إيميل)")
            for p in packages) + "\n\nلكل مندوب ملف PDF واحد للطباعة وملف مضغوط في فولدر الخطابات.")

    def open_letters(self):
        if self.cycle:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.win.folder.files_dir(self.cycle["month"], "letters")))

    def send(self):
        if not self.win.can_edit():
            return
        if not self.packages:
            warn(self, "أصدر الخطابات أولًا — يُرسل آخر إصدار فقط.")
            return
        cfg = self.win.mail_config()
        if not cfg:
            warn(self, "اضبط إعدادات الإيميل أولًا من شاشة الإعدادات، أو أرسل الملفات يدويًا من فولدر الخطابات.")
            return
        month = month_label(self.cycle["month"])
        forms = all(l["kind"] == "UPD" for p in self.packages for l in p["letters"])
        stage = "نموذج تحديث بيانات العميل" if forms else self.stage.currentText()
        ask_for = ("نرجو تسليمها للعملاء لتعبئتها (وخاصة الإيميل الرسمي) وتوقيعها وختمها، وإعادتها لنا."
                   if forms else "نرجو تسليمها للعملاء ومتابعة السداد.")
        mails = [{"rep": p["rep"], "to": p["email"], "subject": f"{stage} — عملاء {p['rep']} — {month}",
                  "body": (f"الأستاذ/ {p['rep']} المحترم،\n\nمرفق {stage} لعملائك ({len(p['letters'])} عميل) لشهر "
                           f"{month}.\n{ask_for}\n\nمع الشكر،\n"
                           "الإدارة المالية — قسم التحصيل والائتمان"),
                  "files": [p["zip"]], "count": f"{len(p['letters'])} خطاب"} for p in self.packages]
        dlg = MailPreviewDialog(self, mails, cfg.get("cc", ""), "مراجعة إيميلات الخطابات قبل الإرسال")
        if dlg.exec() != QDialog.Accepted:
            return
        msgs = [(m["to"], m["subject"], m["body"], m["files"]) for m in dlg.selected()]
        if not msgs:
            return
        try:
            with Progress(self, "إرسال الخطابات للمناديب") as bar:
                bar.step(0, "الاتصال بخادم الإيميل")
                results = mailer.send_all(cfg, msgs, lambda d, t: bar(d, t, "إيميل مرسل"))
        except Exception as e:  # noqa: BLE001
            error(self, f"تعذر الاتصال بخادم الإيميل:\n{e}")
            return
        ok = [r for r in results if r[1]]
        self.win.db.log("إرسال خطابات", f"{stage}: {len(ok)} من {len(results)}", cycle_id=self.cycle["id"])
        info(self, "\n".join(f"{'✔' if r[1] else '✖'} {r[0]}" + ("" if r[1] else f" — {r[2]}") for r in results))

    def export(self):
        if not self.cycle:
            return
        path, _ = QFileDialog.getSaveFileName(self, "تصدير", os.path.join(os.path.expanduser("~"),
                                              f"متابعة التحصيل {self.cycle['month']}.xlsx"), "Excel (*.xlsx)")
        if not path:
            return
        import openpyxl
        from openpyxl.styles import Font, PatternFill
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.sheet_view.rightToLeft = True
        head = COLS[1:]
        ws.append(head)
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="12355B")
        for r in self.visible_rows():
            ws.append([r["code"], r["name"], r["rep_name"], stages.balance_of(r), r["overdue"], r["paid"] or 0,
                       r["pct"] or 0, stages.balance_after(r), match_text(r), unmatched_reason(r), r["status"],
                       stages.KIND_NAMES.get(r["kind"], ""), r["amount"], r["reason"]])
        for row in ws.iter_rows(min_row=2):
            for c in (3, 4, 5, 7, 12):
                row[c].number_format = "#,##0.00"
            row[6].number_format = "0%"
        for col, w in zip("ABCDEFGHIJKLMN", (12, 40, 20, 14, 14, 14, 9, 14, 12, 30, 22, 22, 14, 40)):
            ws.column_dimensions[col].width = w
        wb.save(path)
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    # ---------------------------------------------------------------- signed statements: open & file names
    def open_signed(self, r):
        p = os.path.join(self.win.folder.path, r.get("signed") or "")
        if not r.get("signed") or not os.path.exists(p):
            warn(self, "ملف الكشف الموقع غير موجود (ربما لم تكتمل مزامنة الدرايف).")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def open_signed_folder(self):
        if self.cycle:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.win.folder.files_dir(self.cycle["month"], "signed")))

    def export_file_names(self):
        """Customer number + name, written the way the signed statements must be named to be uploaded at once."""
        if not self.cycle:
            return
        rows = self.visible_rows()
        if not rows:
            warn(self, "لا يوجد عملاء في القائمة المعروضة.")
            return
        from ..day1 import safe_name
        default = os.path.join(QSettings().value("last_dir", os.path.expanduser("~")),
                               f"أسماء ملفات المطابقات {self.cycle['month']}.xlsx")
        path, _ = QFileDialog.getSaveFileName(self, "تصدير أسماء ملفات المطابقات", default, "Excel (*.xlsx)")
        if not path:
            return
        if not path.lower().endswith(".xlsx"):
            path += ".xlsx"
        import openpyxl
        from openpyxl.styles import Font, PatternFill
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "أسماء الملفات"
        ws.sheet_view.rightToLeft = True
        ws.append(["اسم الملف المطلوب (انسخه وسمِّ به ملف المطابقة)", "رقم العميل", "اسم العميل", "المندوب",
                   "المطابقة"])
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="12355B")
        for r in sorted(rows, key=lambda x: (x["rep_name"] or "", x["code"])):
            ws.append([f"{r['code']} - {safe_name(r['name'] or '')}", r["code"], r["name"], r["rep_name"],
                       match_text(r)])
        for row in ws.iter_rows(min_row=2, max_col=2):
            for cell in row:
                cell.number_format = "@"
        for col, w in zip("ABCDE", (55, 14, 40, 22, 14)):
            ws.column_dimensions[col].width = w
        ws.freeze_panes = "A2"
        try:
            wb.save(path)
        except OSError as e:
            error(self, f"تعذر الحفظ (الملف مفتوح؟):\n{e}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
