from app.services.calendar_service import _parse_ics_datetime


def test_parse_ics_datetime_with_seconds():
    out = _parse_ics_datetime("20260501T093000")
    assert out is not None
    assert out.startswith("2026-05-01T09:30")


def test_parse_ics_datetime_without_seconds():
    out = _parse_ics_datetime("20260501T0930")
    assert out is not None
    assert out.startswith("2026-05-01T09:30")


def test_parse_ics_all_day():
    out = _parse_ics_datetime("20260501")
    assert out is not None
    assert out.startswith("2026-05-01T00:00")
