from __future__ import annotations

from typing import Any, Callable


VALID_MAIL_FILTERS = ("all", "unread", "read")


def resolve_chat_brief_tool_defaults(
    conn: Any,
    kv_get_fn: Callable[[Any, str], str | None],
    *,
    limit_key: str,
    filter_key: str,
    default_limit: int = 10,
    default_filter: str = "all",
) -> tuple[int, str]:
    raw_lim = (kv_get_fn(conn, limit_key) or "").strip()
    try:
        lim = int(raw_lim)
    except ValueError:
        lim = default_limit
    lim = max(1, min(30, lim))

    raw_mf = (kv_get_fn(conn, filter_key) or "").strip().lower()
    if raw_mf not in VALID_MAIL_FILTERS:
        raw_mf = default_filter
    return lim, raw_mf


def resolve_generate_brief_params(
    args: dict[str, Any],
    *,
    default_limit: int,
    default_filter: str,
) -> tuple[int, int, str]:
    raw_lim = args.get("limit")
    if raw_lim is None:
        limit = default_limit
    else:
        try:
            limit = int(raw_lim)
        except (TypeError, ValueError):
            limit = default_limit
    limit = max(1, min(30, limit))

    raw_mf = args.get("mail_filter")
    if raw_mf is None:
        mail_filter = default_filter
    else:
        s = str(raw_mf).strip().lower()
        if not s:
            mail_filter = default_filter
        elif s in VALID_MAIL_FILTERS:
            mail_filter = s
        else:
            mail_filter = default_filter

    raw_mbe = args.get("max_body_each")
    if raw_mbe is None:
        mbe = 3500
    else:
        try:
            mbe = int(raw_mbe)
        except (TypeError, ValueError):
            mbe = 3500
    mbe = max(500, min(16000, mbe))
    return limit, mbe, mail_filter


def resolve_imap_unread_params(
    args: dict[str, Any],
    *,
    default_limit: int,
) -> tuple[int, int]:
    raw_me = args.get("max_emails")
    if raw_me is None:
        max_em = default_limit
    else:
        try:
            max_em = int(raw_me)
        except (TypeError, ValueError):
            max_em = default_limit
    max_em = max(1, min(30, max_em))

    raw_mbe = args.get("max_body_each")
    if raw_mbe is None:
        mbe = 3500
    else:
        try:
            mbe = int(raw_mbe)
        except (TypeError, ValueError):
            mbe = 3500
    mbe = max(500, min(16000, mbe))
    return max_em, mbe
