"""مطابقات نهاية العام: every customer with a balance, a form before each statement, credit balances flagged."""
import os
import zipfile

from pypdf import PdfReader

from coll import aging, cycles, day1, direct, stages
from coll import statements as ST
from coll.db import DB
from coll.storage import DataFolder
from tests.test_aging_reps import HEADER
from tests.test_storage_db_day1 import blank_pdf

ROWS = [["تقرير أعمار"], [], HEADER,
        ["الغربية", "جدة", "سالم", "90000001", "عميل أ", "A", "آجل", 800, 0, 0, 0, 0],       # nothing overdue
        ["الغربية", "جدة", "سالم", "90000002", "عميل ب", "A", "آجل", -250, 0, 0, 0, 0],      # credit balance
        ["الغربية", "جدة", "خالد", "90000003", "عميل ج", "B", "عهدة", 0, 0, 0, 0, 0],        # no balance
        ["الغربية", "جدة", "سالم", "90000004", "عميل د", "A", "آجل", 0, 0, 0, 40, 0]]       # overdue, small balance


def _setup(tmp_path, monkeypatch):
    folder = DataFolder(str(tmp_path / "data"))
    db = DB(folder.db_path, "tester")
    db.set_setting("company", "شركة الاختبار")
    db.save_rep({"name": "سالم عبدالله", "email": "salem@example.com", "emp_no": "1", "branch": "", "title": ""})
    db.set_alias("سالم", db.reps()[0]["id"])
    first, mapping = aging.guess_columns(ROWS)
    recs = aging.read_rows(ROWS, first, mapping)
    db.upsert_from_aging(recs)
    # a monthly December cycle exists too: the two must live side by side
    db.create_cycle("2026-12", "aging.xlsx", "2026-12-01", aging.group_customers(recs, 30, 60))
    grouped = aging.group_customers(recs, 30, 60, 1.0, 0, None, by_balance=True)
    db.create_cycle(cycles.month_key(2026), "aging.xlsx", "2026-12-31", grouped, kind=cycles.YEAR_END)
    return folder, db, recs


def test_year_end_is_a_separate_cycle_with_everyone_who_has_a_balance(tmp_path, monkeypatch, qapp):
    folder, db, recs = _setup(tmp_path, monkeypatch)
    ye = db.cycles("year_end")
    assert [c["month"] for c in ye] == ["2026-YE"] and [c["month"] for c in db.cycles()] == ["2026-12"]
    cyc = ye[0]
    required = {c["code"] for c in db.cycle_customers(cyc["id"], required_only=True)}
    assert required == {"90000001", "90000002", "90000004"}      # 800 (not late), -250 (credit), 40
    monthly = db.cycle("2026-12")
    assert {c["code"] for c in db.cycle_customers(monthly["id"], required_only=True)} == {"90000004"}
    assert db.previous_cycle("2027-01")["month"] == "2026-12"    # the year-end cycle is never «last month»

    credit = blank_pdf(tmp_path / "credit.pdf", 3)
    fake = [ST.Section("90000001", "عميل أ", "1140101", "العملاء", credit, [0], 800.0),
            ST.Section("90000002", "عميل ب", "1140101", "العملاء", credit, [1], -250.0),
            ST.Section("90000004", "عميل د", "1140101", "العملاء", credit, [2], 40.0)]
    for s in fake:
        s.date_to = "2026-12-31"
    monkeypatch.setattr(ST, "read_pdf", lambda p, progress=None: (fake, []))
    day1.attach_file(db, folder, cyc, credit, "credit")
    rows = {r["code"]: r for r in day1.review(db, cyc)}
    assert "رصيد دائن" in rows["90000002"]["warning"] and "رصيد دائن" not in rows["90000001"]["warning"]

    packages = day1.build_packages(db, folder, cyc)
    salem = packages[0]
    assert salem["email"] == "salem@example.com" and len(salem["customers"]) == 3
    one = [f for f in os.listdir(salem["dir"]) if f.startswith("90000001")][0]
    pdf = PdfReader(os.path.join(salem["dir"], one))
    assert len(pdf.pages) == 2                                   # the form, then the 1-page statement
    # the statement here is a blank page (nothing drawn), the form is drawn by Qt: tell them apart without fonts or text
    def is_statement(page):
        c = page.get_contents()
        return c is None or not c.get_data().strip()
    assert not is_statement(pdf.pages[0]) and is_statement(pdf.pages[1])          # the form first, then the statement
    assert "نهاية العام 2026" in os.path.basename(salem["zip"])
    assert "قائمة العملاء.xlsx" in zipfile.ZipFile(salem["zip"]).namelist()

    db.set_setting("ye_form_position", "after")
    day1.build_packages(db, folder, cyc)
    after = PdfReader(os.path.join(salem["dir"], one))
    assert len(after.pages) == 2 and is_statement(after.pages[0]) and not is_statement(after.pages[1])

    # direct confirmation: no payment rule, the customer needs an e-mail
    db.update_cycle_customer(cyc["id"], "90000001", matched=None)
    cand = {c["code"] for c in direct.candidates(db, cyc)}
    assert cand == {"90000001", "90000002", "90000004"}
    c = db.customer("90000001")
    c["email"] = "a@example.com"
    db.save_customer(c)
    mails, problems = direct.mails(db, folder, cyc, ["90000001", "90000002"])
    assert len(mails) == 1 and "نهاية العام 2026" in mails[0]["subject"] and len(problems) == 1
    assert stages.derive_status  # statuses still derive (no letters stage is involved in this cycle)


def _stub_win(folder, db):
    from PySide6.QtWidgets import QWidget

    class Win(QWidget):
        readonly = False
        def can_edit(self, silent=False): return True
        def update_banner(self): pass
        def mail_config(self): return None
        def open_customer(self, code): pass
    w = Win()
    w.db, w.folder = db, folder
    return w


def test_year_end_screens_and_report(tmp_path, monkeypatch, qapp):
    from coll import stages as S, ye_report
    from coll.ui.cycle_page import CyclePage
    from coll.ui.follow_page import FollowPage
    from coll.ui.ye_report_page import YearEndReportPage
    folder, db, recs = _setup(tmp_path, monkeypatch)
    cyc = db.cycles("year_end")[0]
    S.set_matched(db, cyc, "90000001", 1, "")
    S.set_matched(db, cyc, "90000004", 0, "فرق في فاتورة")
    win = _stub_win(folder, db)

    cp = CyclePage(win, year_end=True)
    cp.load()
    assert cp.cycle["month"] == "2026-YE" and cp.table.rowCount() == 3 and cp.table.isColumnHidden(5)
    cp.f_status.setCurrentIndex(cp.f_status.findText("رصيد دائن (لصالح العميل)"))
    assert cp.table.rowCount() == 1 and cp.table.item(0, 0).text() == "90000002"
    assert "أرصدة دائنة" in cp.summary.text()
    normal = CyclePage(win)
    normal.load()
    assert normal.cycle["month"] == "2026-12" and not normal.table.isColumnHidden(5)

    fp = FollowPage(win, year_end=True)
    fp.load()
    assert fp.table.rowCount() == 3 and "أرصدة دائنة: 1" in fp.summary.text() and "مطابق: 1" in fp.summary.text()
    fp.f_side.setCurrentIndex(2)                      # credit balances only
    assert fp.table.rowCount() == 1
    fp.f_side.setCurrentIndex(0)
    fp.f_match.setCurrentIndex(fp.f_match.findText("غير مطابق"))
    assert [fp.table.item(i, 1).text() for i in range(fp.table.rowCount())] == ["90000004"]
    fp.clear_filters()
    fp.view.setCurrentIndex(fp.V_DIRECT)
    assert fp.table.rowCount() == 2                   # matched customers are not in the direct confirmation list

    rows = ye_report.customer_rows(db, cyc)
    s = ye_report.summarize(rows)
    assert s["customers"] == 3 and s["credit_count"] == 1 and s["مطابق"] == 1 and s["غير مطابق"] == 1
    rp = YearEndReportPage(win)
    rp.load()
    assert rp.table.rowCount() == 1 and "(250.00)" in rp.cards["credit"].value.text()
    out = str(tmp_path / "ye.xlsx")
    ye_report.export_excel(db, cyc, out)
    import openpyxl
    wb = openpyxl.load_workbook(out)
    assert wb.sheetnames == ["الملخص", "حسب المندوب", "العملاء", "أرصدة دائنة", "غير المطابقين", "لم يرجع بعد"]
    assert wb["أرصدة دائنة"].max_row == 2
