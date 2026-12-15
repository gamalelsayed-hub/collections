"""Attaching the data update form signed by the customer (right click on the customer)."""
import os

from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QInputDialog

from .. import direct
from .widgets import error, warn


def attach_signed_form(parent, win, code, name, cycle=None):
    """Choose the signed form (PDF / photo), keep it with the customer's documents and ask for the customer's official
    e-mail written on it (optional). Returns True when the form was attached."""
    if not win.can_edit():
        return False
    start = QSettings().value("last_dir", os.path.expanduser("~"))
    path, _ = QFileDialog.getOpenFileName(parent, f"نموذج تحديث البيانات الموقع — {name}", start,
                                          "PDF / صور (*.pdf *.jpg *.jpeg *.png)")
    if not path:
        return False
    QSettings().setValue("last_dir", os.path.dirname(path))
    db = win.db
    email = (db.customer(code) or {}).get("email") or ""
    while True:
        text, ok = QInputDialog.getText(parent, "إيميل العميل الرسمي",
                                        f"الإيميل المكتوب في النموذج لـ {name} (اختياري — يُحفظ في بطاقة العميل للمصادقة "
                                        "المباشرة):", text=email)
        text = text.strip() if ok else ""
        if not text or "@" in text and "." in text.split("@")[-1]:
            break
        warn(parent, "الإيميل غير صحيح، اكتبه كاملًا مثل name@company.com أو اتركه فاضيًا.")
        email = text
    try:
        direct.attach_signed_form(db, win.folder, code, path, text, cycle)
    except OSError as e:
        error(parent, f"تعذر نسخ الملف:\n{e}")
        return False
    return True


def open_signed_form(parent, win, code):
    rec = direct.signed_form(win.db, code)
    p = os.path.join(win.folder.path, rec["path"]) if rec else ""
    if not p or not os.path.exists(p):
        warn(parent, "لا يوجد نموذج موقع لهذا العميل (أو لم تكتمل مزامنة الدرايف).")
        return
    QDesktopServices.openUrl(QUrl.fromLocalFile(p))

