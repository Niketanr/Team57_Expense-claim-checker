import pytest

from claimcheck import parse


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Date: 03/04/2026", "2026-04-03"),  # day first
        ("14-Mar-2026 21:40", "2026-03-14"),
        ("22 March 2026, 10:45 PM", "2026-03-22"),
        ("Dt: 16.03.2026", "2026-03-16"),
        ("2026-03-16", "2026-03-16"),
        ("Date 07/08/25", "2025-08-07"),  # two-digit year
        ("9-Jan-26", "2026-01-09"),
        ("Bill AR/26/03/09", None),  # a bill number, not a date
        ("31/02/2026", None),  # not a real date
        ("no date", None),
    ],
)
def test_parse_date(text, expected):
    assert parse.parse_date(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("10:45 PM", "22:45"),
        ("12:05 AM", "00:05"),
        ("12:05 PM", "12:05"),
        ("21:40", "21:40"),
        ("25:99", None),
        ("", None),
    ],
)
def test_parse_time(text, expected):
    assert parse.parse_time(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Subtotal 440.00\nGrand Total 462.00", (462.0, False)),
        ("Total Rs. 1,940/-", (1940.0, False)),
        ("Total 300.00\nAmount payable 360.00", (None, True)),  # two different totals
        ("Total: Rs 3?00", (None, True)),  # smudged digit
        ("Amount 515.00", (515.0, False)),
        ("Item Qty Amount\nTea 20\nTotal 20", (20.0, False)),
        ("Amount 200\nTotal 236", (236.0, False)),  # a named total wins
        ("Amount 200\nAmount 150", (None, True)),
        ("Tax amount 12", (None, False)),
        ("Tea 20", (None, False)),
    ],
)
def test_find_total(text, expected):
    assert parse.find_total(text) == expected


def test_gst_needs_the_official_format():
    assert parse.find_gst("GSTIN: 27ABCDE1234F1Z5") == "27ABCDE1234F1Z5"
    assert parse.find_gst("GSTIN: 27ABC") is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Check-in 01/04/2026 Check-out 03/04/2026", 2),
        ("Arrival: 05-Apr-2026  Departure: 06-Apr-2026", 1),
        ("Room rent 2 days", 2),
        ("Room 4600", None),
    ],
)
def test_find_nights(text, expected):
    assert parse.find_nights(text) == expected
