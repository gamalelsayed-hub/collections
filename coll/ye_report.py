"""Reports of the year-end reconciliation cycle: where every customer stands (statement, sent, matched, not matched,
credit balances) and the Excel report for the management."""
from . import stages


def match_label(c):
    if c["matched"] == 1:
        return "مطابق"
    if c["matched"] == 0:
        return "غير مطابق"
    return "لم يرد" if (c.get("match_reason") or "").startswith("لم يرد") else "لم يرجع بعد"


def customer_rows(db, cycle):
    """One row per customer of the cycle with his balance, statement, sending and matching."""
    cid = cycle["id"]
    sent = {r[0] for r in db.con.execute("SELECT DISTINCT code FROM events WHERE cycle_id=? AND kind='إرسال كشف'", (cid,))}
    reps, out = {}, []
    for c in db.cycle_customers(cid, required_only=True):
        if c["rep_name"] not in reps:
            rep = db.rep_for(c["rep_name"])
            reps[c["rep_name"]] = rep["name"] if rep else (c["rep_name"] or "بدون مندوب")
        bal = stages.balance_of(c)
        out.append({**c, "rep": reps[c["rep_name"]], "balance_used": bal,
                    "side": "دائن (لصالح العميل)" if bal < -0.005 else "مدين",
                    "match": match_label(c), "sent": c["code"] in sent or bool(c.get("direct_sent")),
                    "has_statement": bool(c["statement"])})
    return out


def summarize(rows):
    debit = [r for r in rows if r["balance_used"] > 0.005]
    credit = [r for r in rows if r["balance_used"] < -0.005]
    s = {"customers": len(rows), "debit_total": sum(r["balance_used"] for r in debit), "debit_count": len(debit),
         "credit_total": sum(r["balance_used"] for r in credit), "credit_count": len(credit),
         "statements": sum(1 for r in rows if r["has_statement"]), "sent": sum(1 for r in rows if r["sent"]),
         "missing": sum(1 for r in rows if r["status"] == "كشف ناقص"),
         "signed": sum(1 for r in rows if r.get("signed")),
         "excluded": sum(1 for r in rows if r["excluded"])}
    for k in ("مطابق", "غير مطابق", "لم يرد", "لم يرجع بعد"):
        s[k] = sum(1 for r in rows if r["match"] == k)
    s["done_pct"] = (s["مطابق"] / len(rows)) if rows else 0.0
    return s


def by_rep(rows):
    groups = {}
    for r in rows:
        groups.setdefault(r["rep"], []).append(r)
    out = [{"rep": rep, **summarize(rs)} for rep, rs in groups.items()]
    out.sort(key=lambda x: -abs(x["debit_total"] + x["credit_total"]))
    return out


def export_excel(db, cycle, path, rep=None):
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    rows = customer_rows(db, cycle)
    if rep:
        rows = [r for r in rows if r["rep"] == rep]
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="12355B")
    money_fmt = "#,##0.00"
    wb = openpyxl.Workbook()

    def sheet(title, headers, widths, first=False):
        ws = wb.active if first else wb.create_sheet()
        ws.title = title
        ws.sheet_view.rightToLeft = True
        ws.append(headers)
        for cell in ws[1]:
            cell.font, cell.fill = head_font, head_fill
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        for i, w in enumerate(widths):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i + 1)].width = w
        ws.freeze_panes = "A2"
        return ws

    s = summarize(rows)
    year = cycle["month"][:4]
    ws = sheet("الملخص", ["البيان", "القيمة"], (44, 22), first=True)
    for label, val, fmt in (
            (f"مطابقات نهاية العام {year}" + (f" — {rep}" if rep else ""), "", None),
            ("عدد العملاء عليهم رصيد", s["customers"], "0"),
            ("أرصدة مدينة (مستحقة لنا على العملاء)", s["debit_total"], money_fmt), ("عدد العملاء المدينين", s["debit_count"], "0"),
            ("أرصدة دائنة (مستحقة للعملاء علينا)", s["credit_total"], money_fmt),
            ("عدد العملاء الدائنين", s["credit_count"], "0"),
            ("كشوف جاهزة", s["statements"], "0"), ("كشوف ناقصة", s["missing"], "0"),
            ("أُرسلت (للمندوب أو للعميل)", s["sent"], "0"), ("وصل الكشف موقعًا", s["signed"], "0"),
            ("مطابق", s["مطابق"], "0"), ("غير مطابق", s["غير مطابق"], "0"), ("لم يرد", s["لم يرد"], "0"),
            ("لم يرجع بعد", s["لم يرجع بعد"], "0"), ("نسبة المطابقة", s["done_pct"], "0%")):
        ws.append([label, val])
        if fmt:
            ws.cell(ws.max_row, 2).number_format = fmt
    ws["A2"].font = Font(bold=True, size=13)

    ws = sheet("حسب المندوب", ["المندوب", "العملاء", "رصيد مدين", "رصيد دائن", "عدد الدائنين", "أُرسل", "مطابق",
                               "غير مطابق", "لم يرد", "لم يرجع بعد", "نسبة المطابقة"],
               (30, 9, 16, 16, 11, 9, 9, 11, 9, 12, 12))
    for r in by_rep(rows):
        ws.append([r["rep"], r["customers"], r["debit_total"], r["credit_total"], r["credit_count"], r["sent"],
                   r["مطابق"], r["غير مطابق"], r["لم يرد"], r["لم يرجع بعد"], r["done_pct"]])
    for row in ws.iter_rows(min_row=2):
        row[2].number_format = row[3].number_format = money_fmt
        row[10].number_format = "0%"

    cols = ["رقم العميل", "اسم العميل", "المندوب", "النوع", "رصيد الأعمار", "رصيد الكشف", "طبيعة الرصيد", "الكشف",
            "أُرسل", "المطابقة", "سبب عدم المطابقة", "كشف موقع", "الحالة", "التنبيهات"]
    widths = (12, 38, 24, 12, 15, 15, 20, 10, 8, 12, 36, 10, 22, 50)

    def line(r):
        return [r["code"], r["name"], r["rep"], r["types"], r["balance"], r["stmt_balance"], r["side"],
                "جاهز" if r["has_statement"] else "ناقص", "نعم" if r["sent"] else "", r["match"],
                "" if r["matched"] == 1 else (r.get("match_reason") or ""), "نعم" if r.get("signed") else "",
                r["status"], r["warning"]]

    for title, pick in (("العملاء", lambda r: True), ("أرصدة دائنة", lambda r: r["balance_used"] < -0.005),
                        ("غير المطابقين", lambda r: r["match"] == "غير مطابق"),
                        ("لم يرجع بعد", lambda r: r["match"] in ("لم يرجع بعد", "لم يرد"))):
        ws = sheet(title, cols, widths)
        for r in rows:
            if pick(r):
                ws.append(line(r))
        for row in ws.iter_rows(min_row=2):
            row[4].number_format = row[5].number_format = money_fmt
    wb.save(path)
    return path
