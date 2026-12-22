"""The year-end reconciliation form: one page filled from the customer's data, put before (or after) his statement
in the same PDF. The text is the template «YE» (edited from the «النماذج» screen)."""
import os

from .letters import fmt_date, money, riyal_words


def balance_of(c):
    """The balance the form states: the statement's (it is attached), else the aging report's."""
    return c["stmt_balance"] if c.get("stmt_balance") is not None else (c.get("balance") or 0)


def nature(balance):
    """The balance as the company states it in the request."""
    if abs(balance) < 0.005:
        return "رصيد صفري"
    return "رصيد مدين للشركة" if balance > 0 else "رصيد دائن لكم لدى الشركة"


def nature_for_customer(balance):
    """The same balance in the customer's own books: what we call debit (he owes us) is credit there."""
    if abs(balance) < 0.005:
        return "رصيد صفري"
    return "رصيد دائن" if balance > 0 else "رصيد مدين"


def statement_date(c, fallback=""):
    """Last day of the customer's statement (the date the balance is «as of»)."""
    dates = [p.get("date_to") for p in c.get("parts") or [] if p.get("date_to")]
    return max(dates) if dates else fallback


def statement_start(c, fallback=""):
    dates = [p.get("date_from") for p in c.get("parts") or [] if p.get("date_from")]
    return min(dates) if dates else fallback


def form_values(db, c, today_iso):
    bal = balance_of(c)
    as_of = statement_date(c, today_iso)
    year = (as_of or today_iso)[:4]
    parts = c.get("parts") or []
    accounts = list(dict.fromkeys(p["account"] for p in parts if p.get("account")))
    names = list(dict.fromkeys(p["account_name"] for p in parts if p.get("account_name")))
    return {"الرصيد": money(abs(bal)), "الرصيد_كتابة": riyal_words(abs(bal)), "طبيعة_الرصيد": nature(bal),
            "طبيعة_الرصيد_لديكم": nature_for_customer(bal), "تاريخ_الكشف": fmt_date(as_of), "السنة": year,
            "من_تاريخ": fmt_date(statement_start(c, f"{year}-01-01")), "نوع_الحساب": c.get("types") or "",
            "اسم_المندوب": c.get("rep_name") or "", "رقم_الحساب_الرئيسي": " + ".join(accounts),
            "اسم_الحساب_الرئيسي": " + ".join(names)}


def render_form(db, folder, cycle, c, out_path, today_iso):
    """The filled form as a PDF on the company's letter paper. Its reference is «year-customer number»: nothing is
    numbered or recorded in the letters register (700 forms would bury the real letters)."""
    from . import stages as S
    cust = dict(db.customer(c["code"]) or {})
    cust.update(code=c["code"], name=c.get("name") or cust.get("name", ""), rep_name=c.get("rep_name") or "")
    extra = form_values(db, c, today_iso)
    serial = f"{extra['السنة']}-{c['code']}"
    amount = abs(balance_of(c))
    return S.render_letter(db, folder, "YE", cust, amount, serial, today_iso, None, out_path, extra)


def merge(form_pdf, statement_pdf, out_pdf, position="before"):
    """form + statement in one file (the statement keeps its own «1 / n» numbering)."""
    from pypdf import PdfReader, PdfWriter
    w = PdfWriter()
    first, second = (form_pdf, statement_pdf) if position != "after" else (statement_pdf, form_pdf)
    for src in (first, second):
        for page in PdfReader(src).pages:
            w.add_page(page)
    tmp = out_pdf + ".tmp"
    with open(tmp, "wb") as f:
        w.write(f)
    os.replace(tmp, out_pdf)
