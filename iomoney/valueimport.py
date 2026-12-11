"""Bringing past values into an account kept by its value alone: a list of days and amounts, pasted from a
spreadsheet (two columns copied) or a CSV file.

Each line is read for its first date and the amount after it ("12/31/25  $243,152.45"); a heading or a line without
both is passed over (named when it holds something). The order of day and month is read from the dates themselves,
or given (dateOrder). The same day twice with the same amount counts once; with two amounts, the first line's wins
and the others are named. A day the account has a value for already is left as it is unless replace is asked for.
A first pass (preview) says what would change; the second one keeps it."""
import datetime as dt
import re
from decimal import Decimal

from iosuite_shared import stamp
from iosuite_shared.errors import Invalid

from iomoney import db, importer, model

MAX_LINES = 20000
SAMPLE = 12


def _cells(text: str) -> list[list[str]]:
    """The lines' cells: split at tabs when there are any (cells copied from a spreadsheet, where "$1,234.56" holds a
    comma), as a CSV file otherwise."""
    text = (text or "").lstrip("\ufeff")
    if "\t" in text:
        return [[c.strip().strip('"') for c in ln.split("\t")] for ln in text.splitlines() if ln.strip()]
    return importer._table(text)


def _line(cells: list[str], order: str) -> tuple:
    """A line's first date and the amount after it (None for what is not there). A line split inside its amount
    ("$1", "234.56" from an unquoted CSV) is read again whole: the date, then the rest."""
    for i, c in enumerate(cells):
        try:
            day = importer.date(c, order)
        except ValueError:
            continue
        rest = cells[i + 1:]
        tries = list(rest)
        n = 1  # "$1", "234", "567.89": an amount cut at its thousands
        while n < len(rest) and re.fullmatch(r"\d{3}(\.\d+)?\)?", rest[n]):
            n += 1
        if n > 1:
            tries.insert(0, ",".join(rest[:n]))
        for c2 in tries:
            try:
                v = importer.amount(c2)
            except ValueError:
                continue
            if v is not None:
                return day, v
        return day, None
    return None, None


def _read(text: str, order: str = None) -> dict:
    table = _cells(text)
    if len(table) > MAX_LINES:
        raise Invalid(f"Up to {MAX_LINES} lines at a time")
    dates = [c for r in table for c in r[:3] if (importer._parts(c) or ("x",))[0] is None]  # those that read both ways
    guessed = False
    if order not in ("mdy", "dmy", "ymd"):
        order, guessed = importer.order_of(dates)
    found, problems = [], []
    today = dt.date.today()
    for n, r in enumerate(table, 1):
        day, value = _line(r, order)
        if day is None or value is None:
            if n > 1 or day is not None:  # the first line may be the headings
                problems.append({"line": n, "why": "no amount" if day else "no date", "text": " ".join(r)[:60]})
            continue
        if day > today:
            problems.append({"line": n, "why": "a day still to come", "text": " ".join(r)[:60]})
            continue
        found.append((n, day, value))
    return {"order": order, "guessed": guessed, "found": found, "problems": problems}


def run(u: dict, a: dict, b: dict) -> dict:
    """{text, preview?, dateOrder? (mdy, dmy, ymd), replace? (true: a day kept already takes the new amount)}."""
    model._may_value(u, a)
    r = _read(str(b.get("text") or ""), b.get("dateOrder"))
    replace = bool(b.get("replace"))
    days: dict = {}
    repeated, clashes = 0, []
    for n, day, value in r["found"]:
        if not a["is_asset"]:
            value = abs(value)  # what is owed, as a positive number
        if day in days:
            if days[day] == value:
                repeated += 1
            else:
                clashes.append({"line": n, "day": day.isoformat(), "value": model.n2(value), "kept": model.n2(days[day])})
            continue
        days[day] = value
    kept = {row["day"]: Decimal(row["balance"]) for row in db.q(
        "SELECT day, balance FROM mny_balances WHERE account_id = %s AND source <> 'estimate'", (a["id"],))}
    rows = []
    for day in sorted(days, reverse=True):
        old = kept.get(day)
        status = "new" if old is None else "same" if old == days[day] else "differs"
        rows.append({"day": day.isoformat(), "value": model.n2(days[day]), "status": status,
                     "was": model.n2(old) if status == "differs" else None})
    count = {s: sum(1 for x in rows if x["status"] == s) for s in ("new", "same", "differs")}
    out = {"dateOrder": r["order"], "guessed": r["guessed"], "total": len(rows), **count, "repeated": repeated,
           "clashes": clashes[:20], "clashCount": len(clashes), "problems": r["problems"][:20], "problemCount": len(r["problems"]),
           "from": rows[-1]["day"] if rows else None, "to": rows[0]["day"] if rows else None,
           "rows": rows[:SAMPLE], "differing": [x for x in rows if x["status"] == "differs"][:SAMPLE], "added": 0, "replaced": 0}
    if b.get("preview"):
        return out
    put = [x for x in rows if x["status"] == "new" or (replace and x["status"] == "differs")]
    if put:
        _keep(u, a, [(x["day"], days[dt.date.fromisoformat(x["day"])]) for x in put])
    out["added"] = count["new"]
    out["replaced"] = count["differs"] if replace else 0
    return out


@stamp.records("iomoney", "asset", "values imported", item=lambda u, a, *x, **k: a["id"])
def _keep(u: dict, a: dict, rows: list[tuple]) -> None:
    db.many("INSERT INTO mny_balances (account_id, day, balance, source, note) VALUES (%s, %s, %s, 'manual', 'Imported') "
            "ON DUPLICATE KEY UPDATE balance = VALUES(balance), source = VALUES(source), note = VALUES(note)",
            [(a["id"], d, v) for d, v in rows])
    model._refresh_balance(a["id"])
