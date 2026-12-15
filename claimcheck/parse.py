"""Plain-code readers for dates, times, money and GST numbers. No LLM here."""

import re
from datetime import date, datetime

GST = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]Z[A-Z0-9]\b")
MONEY = re.compile(r"(?<![\w.,/-])\d[\d,]*(?:\.\d{1,2})?(?![\w?,]|\.\d|/\d)")
# The edges stop part of a bill number such as AR/26/03/09 from being read as a date.
DATE = re.compile(
    r"(?<![\w/.-])(\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[/.-]\d{1,2}[/.-](?:\d{4}|\d{2})"
    r"|\d{1,2}[ -][A-Za-z]{3,9}[ ,-]+(?:\d{4}|\d{2}))(?![\w/-]|\.\d|:\d)"
)
TIME = re.compile(r"\b(\d{1,2}):(\d{2})(?::\d{2})?\s*([AaPp])?\.?(?:[Mm]\b)?")
# Lines that state the final amount. "Sub total" is deliberately excluded.
TOTAL = re.compile(
    r"(?<!sub )(?<!sub-)(?<!sub)\b(?:total|amount payable|net payable|balance due|amount paid"
    r"|amount due|paid|fare)\b",
    re.I,
)
STRONG_TOTAL = re.compile(
    r"(?<!sub )(?<!sub-)(?<!sub)\b(?:total|payable|balance due|amount paid|amount due)\b", re.I
)
# Used only when no line names a total. "Tax amount" and "Taxable amount" do not match.
AMOUNT = re.compile(r"^\s*(?:net |bill |final )?(?:amount|amt)\b", re.I)
IN = r"(?:check-?\s?in|arrival)\D{0,12}"
OUT = r"(?:check-?\s?out|departure)\D{0,12}"


def parse_amount(text: str) -> float | None:
    found = MONEY.findall(text)
    return float(found[-1].replace(",", "")) if found else None


def parse_date(text: str) -> str | None:
    """Return an ISO date. Numeric dates are read day first, as on Indian bills."""
    match = DATE.search(text)
    if not match:
        return None
    raw = re.sub(r"[/. ,-]+", "-", match.group(1))
    for pattern in ("%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y", "%d-%B-%Y", "%d-%m-%y", "%d-%b-%y", "%d-%B-%y"):
        try:
            return datetime.strptime(raw, pattern).date().isoformat()
        except ValueError:
            continue
    return None  # for example 31/02/2026


def parse_time(text: str) -> str | None:
    match = TIME.search(text)
    if not match:
        return None
    hour, minute, half = int(match[1]), int(match[2]), (match[3] or "").lower()
    if half == "p" and hour < 12:
        hour += 12
    if half == "a" and hour == 12:
        hour = 0
    return f"{hour:02d}:{minute:02d}" if hour < 24 and minute < 60 else None


def find_gst(text: str) -> str | None:
    match = GST.search(text.upper())
    return match.group(0) if match else None


def find_nights(text: str) -> int | None:
    """Use check-in and check-out dates first, then wording such as '2 nights'."""
    start = re.search(IN + r"(" + DATE.pattern + ")", text, re.I)
    end = re.search(OUT + r"(" + DATE.pattern + ")", text, re.I)
    if start and end:
        first, last = parse_date(start.group(1)), parse_date(end.group(1))
        if first and last:
            nights = (date.fromisoformat(last) - date.fromisoformat(first)).days
            return nights if nights > 0 else None
    match = re.search(r"\b(\d{1,2})\s*(?:nights?|days?)\b", text, re.I)
    return int(match.group(1)) if match and int(match.group(1)) > 0 else None


def find_total(text: str) -> tuple[float | None, bool]:
    """Return (total, is_unclear). Conflicting or smudged totals are unclear."""
    lines = text.splitlines()
    total_lines = [line for line in lines if STRONG_TOTAL.search(line)]
    total_lines = total_lines or [line for line in lines if TOTAL.search(line)]
    total_lines = total_lines or [line for line in lines if AMOUNT.search(line)]
    if any(re.search(r"\d\?|\?\d", line) for line in total_lines):
        return None, True
    amounts = {a for line in total_lines if (a := parse_amount(line)) is not None}
    if len(amounts) == 1:
        return amounts.pop(), False
    return None, len(amounts) > 1
