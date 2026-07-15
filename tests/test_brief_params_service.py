from app.services.brief_params_service import (
    resolve_chat_brief_tool_defaults,
    resolve_generate_brief_params,
    resolve_imap_unread_params,
)


def test_resolve_chat_brief_tool_defaults_fallbacks():
    store = {"lim": "x", "mf": "weird"}

    def kv(_conn, key):
        return store.get(key)

    lim, mf = resolve_chat_brief_tool_defaults(
        object(), kv, limit_key="lim", filter_key="mf", default_limit=10, default_filter="unread"
    )
    assert lim == 10
    assert mf == "unread"


def test_resolve_generate_brief_params_with_defaults():
    limit, mbe, mf = resolve_generate_brief_params({}, default_limit=7, default_filter="unread")
    assert limit == 7
    assert mbe == 3500
    assert mf == "unread"


def test_resolve_imap_unread_params_clamp():
    max_em, mbe = resolve_imap_unread_params({"max_emails": 999, "max_body_each": 1}, default_limit=6)
    assert max_em == 30
    assert mbe == 500
