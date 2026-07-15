from app.services.intent_router_service import (
    INTENT_CALENDAR_ADD,
    INTENT_CALENDAR_DELETE,
    INTENT_CALENDAR_QUERY,
    INTENT_CONFIRM,
    route_intent,
)


def test_route_confirm_intent():
    out = route_intent("确认")
    assert out["intent"] == INTENT_CONFIRM
    assert out["confidence"] > 0.9


def test_route_calendar_delete_intent():
    out = route_intent("删除今天上午的日程")
    assert out["intent"] == INTENT_CALENDAR_DELETE


def test_route_calendar_add_intent():
    out = route_intent("帮我添加进日程，今天上午十点去超市")
    assert out["intent"] == INTENT_CALENDAR_ADD


def test_route_calendar_query_intent():
    out = route_intent("今天日程有哪些？")
    assert out["intent"] == INTENT_CALENDAR_QUERY


def test_route_calendar_add_from_execution_phrase():
    out = route_intent("按照你的安排给我今天的日程")
    assert out["intent"] == INTENT_CALENDAR_ADD
