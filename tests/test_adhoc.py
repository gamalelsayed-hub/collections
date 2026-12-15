"""Letters issued by hand from the customers screen, outside the cycle."""
import os

from coll import adhoc, stages
from tests.test_stages import setup_cycle


def test_exceptional_letters_leave_the_cycle_alone(tmp_path, qapp):
    folder, db, cyc = setup_cycle(tmp_path)
    before = {c["code"]: (c["level"], c["status"], c["upd_serial"]) for c in db.cycle_customers(cyc["id"])}
    codes = [c["code"] for c in db.cycle_customers(cyc["id"], required_only=True)][:2]
    rows = {r["code"]: r for r in adhoc.rows_for(db, codes, "1003")}
    assert all(r["amount"] > 0 and r["notes"].startswith("من دورة") for r in rows.values())

    pk = adhoc.issue(db, folder, [{"code": c, "kind": "1003", "amount": rows[c]["amount"]} for c in codes],
                     "2026-12-03")
    assert sum(len(p["letters"]) for p in pk) == 2
    assert all(os.path.exists(p["zip"]) and os.path.exists(p["combined"]) for p in pk)
    letters = [l for l in db.letters() if l["exceptional"]]
    assert len(letters) == 2 and all(l["cycle_id"] is None and l["serial"] for l in letters)
    after = {c["code"]: (c["level"], c["status"], c["upd_serial"]) for c in db.cycle_customers(cyc["id"])}
    assert after == before                       # stage, status and forms of the cycle are untouched

    upd = adhoc.issue(db, folder, [{"code": codes[0], "kind": "UPD", "amount": 0}], "2026-12-03")
    assert upd[0]["letters"][0]["kind"] == "UPD" and "1005" in upd[0]["dir"]
    # the serial numbers keep counting across the cycle's letters and the exceptional ones
    assert len({l["serial"] for l in db.letters()}) == len(db.letters())


def test_legal_letter_uses_the_promissory_note_version_and_unknown_customer_needs_an_amount(tmp_path, qapp):
    folder, db, cyc = setup_cycle(tmp_path)
    code = db.cycle_customers(cyc["id"], required_only=True)[0]["code"]
    c = db.customer(code)
    c.update(has_pn=1, pn_no="55", pn_value=1000.0)
    db.save_customer(c)
    assert adhoc.kind_for(db, "1004", code) == "1004PN" and adhoc.kind_for(db, "1003", code) == "1003"
    db.save_customer({**db.customer(code), "code": "70000001", "name": "عميل بدون دورة", "has_pn": 0})
    r = adhoc.rows_for(db, ["70000001"], "1003")[0]
    assert r["amount"] == 0 and r["problem"] and "اكتب المبلغ" in r["notes"]
    assert not adhoc.rows_for(db, ["70000001"], "UPD")[0]["problem"]       # a form needs no amount
    pk = adhoc.issue(db, folder, [{"code": code, "kind": "1004PN", "amount": 700.0}], "2026-12-03")
    assert pk[0]["letters"][0]["kind"] == "1004PN"
    assert stages.KIND_NAMES["1004PN"]


def _win(folder, db):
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


def test_customers_screen_select_rep_and_issue(tmp_path, qapp, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    from coll.ui.people_pages import AdhocDialog, CustomersPage
    folder, db, cyc = setup_cycle(tmp_path)
    win = _win(folder, db)
    page = CustomersPage(win)
    page.load()
    rep = next(r for r in {c["rep_name"] for c in db.customers().values()} if r)
    page.f_rep.setCurrentIndex(page.f_rep.findText(rep))
    page.table.selectAll()
    mine = [c["code"] for c in db.customers().values() if c["rep_name"] == rep]
    assert page.table.rowCount() == len(mine) and page.sel_lbl.text() == f"المحدد: {len(mine)} عميل"

    dlg = AdhocDialog(win, "1003", mine)
    assert dlg.table.rowCount() == len(mine) and dlg.ok.isEnabled()
    # a customer with nothing owed starts unchecked; typing an amount over it is allowed
    monkeypatch.setattr("coll.ui.people_pages.ask", lambda *a, **k: True)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: None)
    for i in range(dlg.table.rowCount()):
        dlg.table.item(i, 0).setCheckState(Qt.Checked)
        dlg.table.item(i, 5).setText("123.45")
    dlg.run()
    done = [l for l in db.letters() if l["exceptional"]]
    assert len(done) == len(mine) and all(l["amount"] == 123.45 and l["kind"] == "1003" for l in done)


def test_signed_update_form_is_attached_and_changes_the_state(tmp_path, qapp, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QInputDialog

    from coll import direct
    from coll.ui import forms
    from coll.ui.follow_page import FollowPage
    folder, db, cyc = setup_cycle(tmp_path)
    code = db.cycle_customers(cyc["id"], required_only=True)[0]["code"]
    pdf = tmp_path / "نموذج موقع.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    days = int(db.setting_num("confirm_days"))
    assert code in {c["code"] for c in direct.candidates(db, cyc)}

    # engine: file kept with the customer, cycle notes it, e-mail saved on the card
    direct.attach_signed_form(db, folder, code, str(pdf), "Info@Example.com")
    rec = direct.signed_form(db, code)
    assert rec["kind"] == "update" and os.path.exists(os.path.join(folder.path, rec["path"]))
    assert db.customer(code)["email"] == "info@example.com"
    row = db.cycle_customer(cyc["id"], code)
    assert row["upd_signed"]
    assert "جاهز لإرسال المصادقة" in direct.state(row, days, "info@example.com")
    assert "اكتب إيميل العميل" in direct.state(row, days, "")
    assert code in {c["code"] for c in direct.candidates(db, cyc)}

    # screen: right click action asks for the file and the e-mail, then refreshes
    win = _win(folder, db)
    other = [c["code"] for c in db.cycle_customers(cyc["id"], required_only=True)][1]
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(pdf), ""))
    answers = iter([("bad-mail", True), ("second@example.com", True)])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: next(answers))
    monkeypatch.setattr("coll.ui.forms.warn", lambda *a, **k: None)
    assert forms.attach_signed_form(win, win, other, "عميل", cyc)
    assert db.customer(other)["email"] == "second@example.com"
    assert len([f for f in db.customer_files(other) if f["kind"] == "update"]) == 1
    page = FollowPage(win)
    assert hasattr(page, "_attach_form")
