"""Letters and data update forms issued by hand from the customers screen, outside the monthly cycle.

The accountant picks a rep (or any customers), then asks for a data update form, a finance letter or a legal letter
for all of them. Nothing in the cycle changes: the customer's stage, status and statement stay as they are, and the
letter is recorded in the register as «استثنائي» with its own serial number. The amount comes from the customer's
latest cycle (balance or overdue, as the setting says) and can be typed over before issuing.
"""
import os

from . import stages as S
from .day1 import fit_path, safe_name

FOLDER = "خطابات استثنائية"       # files/<FOLDER>/<date>/<letter type>/<rep>/...
KINDS = {"UPD": "نموذج تحديث بيانات", "1003": "خطاب الإدارة المالية", "1004": "خطاب الإدارة القانونية"}
FOLDERS = {"UPD": "1005 نموذج تحديث بيانات", "1003": "1003 خطاب مالي", "1004": "1004 خطاب قانوني"}


def kind_for(db, base, code):
    """The legal letter has two versions: the promissory-note one for a customer who has a note."""
    if base == "1004" and (db.customer(code) or {}).get("has_pn"):
        return "1004PN"
    return base


def latest_row(db, code):
    """(cycle, the customer's row in it) from the newest cycle that contains the customer, else (None, None)."""
    for cyc in db.cycles():                      # newest first
        c = db.cycle_customer(cyc["id"], code)
        if c is not None:
            return cyc, c
    return None, None


def default_amount(db, code, base_kind):
    """Letter amount from the latest cycle (setting letter_amount); a data update form has no amount (0)."""
    if base_kind == "UPD":
        return 0.0, ""
    cyc, c = latest_row(db, code)
    if c is None:
        return 0.0, "ليس في أي دورة — اكتب المبلغ"
    return S.remaining(c, db.setting("letter_amount")), f"من دورة {cyc['month']}"


def rows_for(db, codes, base_kind):
    """What the screen shows before issuing: one row per customer with the default amount and its source."""
    masters = db.customers()
    out = []
    for code in codes:
        m = masters.get(code) or {}
        amount, source = default_amount(db, code, base_kind)
        notes = [source] if source else []
        if not m.get("rep_name"):
            notes.append("بدون مندوب (يدخل في ملف «بدون مندوب»)")
        if m.get("perm_exclude"):
            notes.append(f"مستثنى دائمًا: {m.get('perm_reason') or ''}")
        out.append({"code": code, "name": m.get("name") or "", "rep_name": m.get("rep_name") or "",
                    "amount": amount, "kind": kind_for(db, base_kind, code), "notes": " | ".join(notes),
                    "problem": base_kind != "UPD" and amount <= 0})
    return out


def issue(db, folder, items, date_iso, progress=None):
    """items: [{code, kind, amount}] (kind is the final one: UPD, 1003, 1004 or 1004PN). One PDF per customer, grouped
    by rep, plus one printable PDF and one ZIP per rep. The cycles are not touched.
    Returns the packages [{rep, email, rep_record, letters, dir, zip, combined}]."""
    masters = db.customers()
    base = folder.files_dir(FOLDER, date_iso)
    by_rep = {}
    for n, it in enumerate(items):
        code, kind = it["code"], it["kind"]
        if progress:
            progress(n, len(items), it.get("name", code))
        cust = dict(masters.get(code) or {"code": code, "name": ""})
        cust.update(code=code, rep_name=cust.get("rep_name") or "")
        rep = db.rep_for(cust["rep_name"]) if cust["rep_name"] else None
        key = rep["name"] if rep else f"بدون مندوب ({cust['rep_name'] or '—'})"
        prev = None if kind == "UPD" else db.last_letter(code)
        serial = db.next_serial(kind)
        out_dir = os.path.join(base, FOLDERS[kind[:4]], safe_name(key))
        pdf = fit_path(out_dir, code, cust.get("name") or "", safe_name(serial))
        try:
            S.render_letter(db, folder, kind, cust, it["amount"], serial, date_iso, prev, pdf)
            db.add_letter(serial, kind, code, None, date_iso, it["amount"], os.path.relpath(pdf, folder.path),
                          prev["serial"] if prev else "", cust["rep_name"], exceptional=1)
            db.log("إصدار استثنائي", f"{serial} — {S.KIND_NAMES.get(kind, kind)} — {it['amount']:,.2f}", code=code)
        except Exception:
            db.con.rollback()           # the serial is not consumed when the letter could not be written
            raise
        e = by_rep.setdefault(key, {"rep": key, "email": rep["email"] if rep else "", "rep_record": rep,
                                    "letters": [], "dir": out_dir})
        e["letters"].append({"code": code, "name": cust.get("name") or "", "serial": serial, "kind": kind,
                             "amount": it["amount"], "pdf": pdf})
    label = KINDS[items[0]["kind"][:4]] if items else "خطابات"
    return S.package(db, folder, {"month": FOLDER}, by_rep, date_iso, label, date_iso)
