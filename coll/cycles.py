"""Cycle kinds: the monthly cycle and the year-end reconciliation («مطابقات نهاية العام»).

A year-end cycle is a cycle of its own: it is stored with the month «YYYY-YE» (so it sits next to the monthly December
cycle without touching it), every customer with a balance is in it, and it has no letters stages.
"""
from datetime import date

NORMAL, YEAR_END = "normal", "year_end"


def is_year_end(cycle):
    return (cycle or {}).get("kind") == YEAR_END


def month_key(year):
    return f"{int(year):04d}-YE"


def year_of(cycle):
    return cycle["month"][:4]


def tag(cycle):
    """Short name for file names and e-mails: «نهاية العام 2026» or the month «2026-10»."""
    return f"نهاية العام {year_of(cycle)}" if is_year_end(cycle) else cycle["month"]


def default_year(today=None):
    """The year being closed: this year from September on (the year-end work starts late in the year), else last."""
    today = today or date.today()
    return today.year if today.month >= 9 else today.year - 1
