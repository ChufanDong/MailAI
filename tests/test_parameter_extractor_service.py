from app.services.parameter_extractor_service import (
    extract_delete_keyword,
    extract_delete_time_bucket,
    extract_schedule_from_text,
)


def test_extract_schedule_from_text_cn_time():
    out = extract_schedule_from_text("今天上午十点去超市")
    assert out is not None
    assert out["title"] == "去超市"
    assert out["start_iso"].endswith("10:00:00")


def test_extract_delete_time_bucket():
    assert extract_delete_time_bucket("删除今天上午的日程") == "morning"
    assert extract_delete_time_bucket("删除今晚的日程") == "afternoon"


def test_extract_delete_keyword():
    kw = extract_delete_keyword("删除今天的去超市那个日程")
    assert "去超市" in kw
