import datetime as dt
from decimal import Decimal

import pytest

from app.ingest.common import norm_key, parse_date, parse_decimal


def test_decimal_parsing_is_exact():
    assert parse_decimal("1,234.50") == Decimal("1234.50")
    assert parse_decimal(0.1 + 0.2) == Decimal("0.30")          # binary float noise removed, no float arithmetic downstream
    assert parse_decimal("KES 650") == Decimal("650.00")
    assert parse_decimal(None) is None and parse_decimal("  ") is None
    assert parse_decimal(2.675) == Decimal("2.68")              # ROUND_HALF_UP on the decimal repr
    with pytest.raises(ValueError):
        parse_decimal("abc")
    with pytest.raises(ValueError):
        parse_decimal(True)


def test_money_sum_has_no_float_drift():
    total = sum((parse_decimal(0.1) for _ in range(10)), Decimal("0"))
    assert total == Decimal("1.00")


def test_dates():
    assert parse_date(dt.datetime(2026, 8, 4))[0] == dt.date(2026, 8, 4)
    assert parse_date("24-Aug-2026")[0] == dt.date(2026, 8, 24)
    assert parse_date("Mon, Aug 31, 2026 12:00 AM")[0] == dt.date(2026, 8, 31)            # legacy sales format
    assert parse_date("13/8/2026") == (dt.date(2026, 8, 13), None, None)                  # unambiguous day/month
    d, flag, _ = parse_date("4/8/2026")
    assert d == dt.date(2026, 8, 4) and flag == "ambiguous"                              # flagged, never silent
    d, flag, _ = parse_date("8/13/2026")
    assert d == dt.date(2026, 8, 13) and flag == "interpreted_mdy"
    assert parse_date("31/02/2026")[2]                                                    # impossible date -> error
    assert parse_date("not a date")[2]
    assert parse_date(45000)[2]                                                           # bare serial number rejected
    assert parse_date(dt.date(1999, 1, 1))[2]                                             # implausible year
    assert parse_date("")[2] == "missing"


def test_name_keys():
    assert norm_key("  KIBOSUA   Glass-Mart ") == "kibosua glass mart"
    assert norm_key("Tom & Jerry") == norm_key("tom and jerry")
