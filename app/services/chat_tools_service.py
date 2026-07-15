from __future__ import annotations

import json
from typing import Any, Callable


CHAT_TOOL_FETCH_EMAIL = "fetch_email_fulltext"
CHAT_TOOL_GENERATE_BRIEF = "generate_email_brief"
CHAT_TOOL_BRIEF_IMAP_UNREAD = "generate_email_brief_imap_unread"
CHAT_TOOL_SET_EMAILS_READ_STATE = "set_emails_read_state"
CHAT_TOOL_CREATE_CALENDAR_PROPOSAL = "create_calendar_proposal"
CHAT_TOOL_CONFIRM_CALENDAR_PROPOSAL = "confirm_calendar_proposal"
CHAT_TOOL_PREPARE_CALENDAR_CHANGES = "prepare_calendar_changes"
CHAT_TOOL_CONFIRM_CALENDAR_CHANGES = "confirm_calendar_changes"
CHAT_TOOL_FIND_CALENDAR_EVENTS = "find_calendar_events"
CHAT_TOOL_SET_CALENDAR_SELECTED_STATE = "set_calendar_events_selected_state"


def build_tool_registry_metadata() -> list[dict[str, Any]]:
    """统一工具元数据：供 Router/Controller 菜单与安全层共享。"""
    return [
        {
            "name": CHAT_TOOL_FETCH_EMAIL,
            "risk_level": "low",
            "requires_confirmation": False,
            "examples": ["查看 ID=12 这封邮件全文", "这封邮件里具体时间地点是什么"],
        },
        {
            "name": CHAT_TOOL_GENERATE_BRIEF,
            "risk_level": "low",
            "requires_confirmation": False,
            "examples": ["最近10封邮件做简报", "只看未读邮件简报"],
        },
        {
            "name": CHAT_TOOL_BRIEF_IMAP_UNREAD,
            "risk_level": "low",
            "requires_confirmation": False,
            "examples": ["拉服务器未读做简报"],
        },
        {
            "name": CHAT_TOOL_SET_EMAILS_READ_STATE,
            "risk_level": "high",
            "requires_confirmation": True,
            "examples": ["把这些邮件标已读", "将这批邮件标未读"],
        },
        {
            "name": CHAT_TOOL_FIND_CALENDAR_EVENTS,
            "risk_level": "low",
            "requires_confirmation": False,
            "examples": ["查找今天海底捞日程", "找咨询会对应 event_id"],
        },
        {
            "name": CHAT_TOOL_SET_CALENDAR_SELECTED_STATE,
            "risk_level": "low",
            "requires_confirmation": False,
            "examples": ["把 12 和 15 号日程设为选中", "取消选中 33 号日程"],
        },
        {
            "name": CHAT_TOOL_PREPARE_CALENDAR_CHANGES,
            "risk_level": "high",
            "requires_confirmation": True,
            "examples": ["准备删除今天上午日程", "准备新增3个行程"],
        },
        {
            "name": CHAT_TOOL_CONFIRM_CALENDAR_CHANGES,
            "risk_level": "high",
            "requires_confirmation": True,
            "examples": ["确认执行刚才提案", "取消刚才提案"],
        },
        {
            "name": CHAT_TOOL_CREATE_CALENDAR_PROPOSAL,
            "risk_level": "high",
            "requires_confirmation": True,
            "examples": ["创建一条待确认日程提案"],
        },
        {
            "name": CHAT_TOOL_CONFIRM_CALENDAR_PROPOSAL,
            "risk_level": "high",
            "requires_confirmation": True,
            "examples": ["确认/取消单条日程提案"],
        },
    ]


def build_chat_tools() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "function": {
                "name": CHAT_TOOL_FETCH_EMAIL,
                "description": (
                    "从本地 SQLite 数据库读取指定主键 id 的邮件全文（清洗后的正文 body_text）及元数据。"
                    "当用户追问活动细节、时间地点、报名链接等，而当前对话里只有摘要/简报、没有全文时必须调用；"
                    "不要猜测或编造正文中不存在的内容。id 来自系统提供的「邮件索引」中的 [ID: 数字] 或用户明确给出的数字。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "email_id": {
                            "type": "integer",
                            "description": "邮件在数据库表 emails 中的主键 id（正整数）。",
                        }
                    },
                    "required": ["email_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": CHAT_TOOL_GENERATE_BRIEF,
                "description": (
                    "根据本地数据库生成合并 Markdown 简报，按入库时间从新到旧取信，并写入本地与面板。"
                    "若用户与对话人设已指定「近 N 封」或「未读/已读」，须在参数中写明；"
                    "若省略 limit/mail_filter，服务端会用 Dashboard 默认补全（不是固定「全部+10」）。"
                    "若返回 ok:false，阅读 assistant_hint，如实告知用户，勿编造简报。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "limit": {
                            "type": "integer",
                            "description": "mail_filter 筛完后取最近多少封 1–30。用户说「近 15 封」→15；未指定时见【简报工具 · Dashboard 默认】的 limit。",
                        },
                        "mail_filter": {
                            "type": "string",
                            "enum": ["all", "unread", "read"],
                            "description": (
                                "all / unread / read。用户或对话人设已要求只看未读或已读时与之对齐；"
                                "均未提及时采用【简报工具 · Dashboard 默认】的 mail_filter。"
                            ),
                        },
                        "max_body_each": {
                            "type": "integer",
                            "description": "可选。每封正文最大字符数 500–16000，默认 3500。",
                        },
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": CHAT_TOOL_BRIEF_IMAP_UNREAD,
                "description": (
                    "针对 IMAP **当前文件夹中服务器未读**邮件：拉取入库（mark_seen=False 不标记已读）后生成合并简报。"
                    "需配置 .env 的 IMAP。若用户要的是**本地库**未读，优先用 generate_email_brief + mail_filter=unread。"
                    "若工具返回 ok:false，根据 error 与 assistant_hint 如实回复，不要编造简报。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "max_emails": {
                            "type": "integer",
                            "description": "最多从服务器拉取几封未读 1–30；省略时由服务端使用与【简报工具 · Dashboard 默认】相同的 limit。",
                        },
                        "max_body_each": {
                            "type": "integer",
                            "description": "可选。每封正文最大字符数 500–16000，默认 3500。",
                        },
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": CHAT_TOOL_SET_EMAILS_READ_STATE,
                "description": (
                    "将指定邮件标为已读或未读（更新本地 imap_seen，并尽量同步邮箱已读状态）。"
                    "**仅当用户在对话中明确要求时调用**（例如指定 [ID: n]、或「把刚才简报里的邮件标已读」）；"
                    "不要仅因看过全文或生成过简报就自动调用。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "ids": {
                            "type": "array",
                            "items": {"type": "integer"},
                            "description": "邮件主键 id 列表，最多 200 条。",
                        },
                        "read": {
                            "type": "boolean",
                            "description": "true=标为已读，false=标为未读。",
                        },
                    },
                    "required": ["ids", "read"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": CHAT_TOOL_CREATE_CALENDAR_PROPOSAL,
                "description": (
                    "根据用户请求先创建一个「待确认」的日程提案，不会直接写入日程表。"
                    "当用户表达“帮我安排进日程表/加入日程”等意图时先调用它，"
                    "再等用户明确确认后再调用确认工具执行。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "日程标题"},
                        "start_iso": {"type": "string", "description": "开始时间 ISO 字符串"},
                        "detail": {"type": "string", "description": "可选备注"},
                        "end_iso": {"type": "string", "description": "可选结束时间 ISO"},
                        "timezone": {"type": "string", "description": "可选时区，默认 Australia/Sydney"},
                        "action_id": {"type": "integer", "description": "可选，关联动作 id"},
                    },
                    "required": ["title", "start_iso"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": CHAT_TOOL_CONFIRM_CALENDAR_PROPOSAL,
                "description": (
                    "对待确认日程提案执行最终确认/取消。"
                    "只有用户明确说“确认/是/同意”时才可 confirm=true。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "proposal_id": {"type": "integer", "description": "待确认提案 ID"},
                        "confirm": {"type": "boolean", "description": "true=确认写入日程；false=取消"},
                    },
                    "required": ["proposal_id", "confirm"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": CHAT_TOOL_PREPARE_CALENDAR_CHANGES,
                "description": (
                    "准备 1 条或多条日程变更（创建/删除），先产出受影响清单并创建待确认提案，"
                    "不会立即执行。必须先向用户展示 affected_preview 并等待确认。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "operations": {
                            "type": "array",
                            "description": "变更数组；每项 op=create 或 delete。",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "op": {"type": "string", "enum": ["create", "delete"]},
                                    "title": {"type": "string"},
                                    "start_iso": {"type": "string"},
                                    "detail": {"type": "string"},
                                    "end_iso": {"type": "string"},
                                    "timezone": {"type": "string"},
                                    "action_id": {"type": "integer"},
                                    "event_id": {"type": "integer"},
                                },
                            },
                        }
                    },
                    "required": ["operations"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": CHAT_TOOL_CONFIRM_CALENDAR_CHANGES,
                "description": (
                    "对 prepare_calendar_changes 产生的 proposal_ids 执行批量确认或取消。"
                    "仅在用户明确同意时 confirm=true。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "proposal_ids": {
                            "type": "array",
                            "items": {"type": "integer"},
                            "description": "待确认提案 ID 列表",
                        },
                        "confirm": {"type": "boolean", "description": "true=执行，false=取消"},
                    },
                    "required": ["proposal_ids", "confirm"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": CHAT_TOOL_FIND_CALENDAR_EVENTS,
                "description": (
                    "按关键词和可选日期检索已存在日程，返回可用于删除的 event_id 列表。"
                    "当用户说“取消某个日程”但未给 event_id 时必须先调用。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "keyword": {"type": "string", "description": "关键词，如“海底捞”“答疑会”"},
                        "date_key": {"type": "string", "description": "可选日期 YYYY-MM-DD"},
                        "limit": {"type": "integer", "description": "返回上限 1-200，默认 30"},
                        "selected_only": {"type": "boolean", "description": "可选。true 时只返回已选中的日程"},
                    },
                    "required": [],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": CHAT_TOOL_SET_CALENDAR_SELECTED_STATE,
                "description": (
                    "批量设置日程是否选中，便于后续 AI 仅处理被选中的日程。"
                    "仅当用户明确要求“选中/取消选中”时调用。"
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "ids": {
                            "type": "array",
                            "items": {"type": "integer"},
                            "description": "日程 event_id 列表",
                        },
                        "selected": {"type": "boolean", "description": "true=选中，false=取消选中"},
                    },
                    "required": ["ids", "selected"],
                },
            },
        },
    ]


def build_email_anchor_block(conn: Any, *, limit: int = 60) -> str:
    lim = max(1, min(120, int(limit)))
    cur = conn.execute(
        """
        SELECT id, subject, from_display, from_addr, date_iso, fetched_at, imap_seen
        FROM emails
        ORDER BY fetched_at DESC
        LIMIT ?
        """,
        (lim,),
    )
    lines: list[str] = [
        "【邮件索引｜以下为本地库中最近入库的邮件（含本地已读/未读），引用时请使用方括号内的整数 id 作为 fetch_email_fulltext 的参数】"
    ]
    for row in cur.fetchall():
        sid = row["id"]
        subj = (row["subject"] or "").strip() or "（无主题）"
        who = (row["from_display"] or row["from_addr"] or "").strip() or "—"
        when = (row["date_iso"] or row["fetched_at"] or "").strip() or "—"
        imap_seen = row["imap_seen"]
        tag = "未读" if (imap_seen is None or int(imap_seen) == 0) else "已读"
        if len(subj) > 100:
            subj = subj[:100] + "…"
        lines.append(f"[ID: {sid}] [{tag}] {subj}  ·  {who}  ·  {when}")
    if len(lines) == 1:
        lines.append("（当前库中暂无邮件）")
    return "\n".join(lines)


def _brief_result_to_tool_json(result: dict[str, Any]) -> str:
    if not result.get("ok"):
        out = dict(result)
        if not out.get("assistant_hint"):
            out["assistant_hint"] = "简报未生成。请根据 error 向用户如实说明原因，不要编造邮件内容或简报正文。"
        return json.dumps(out, ensure_ascii=False)
    brief_full = result.get("brief") or ""
    cap = 28000
    truncated = len(brief_full) > cap
    brief_out = brief_full[:cap] + (
        "\n…[简报过长已截断；全文已写入网页「简报输出」与本地库]" if truncated else ""
    )
    payload: dict[str, Any] = {
        "ok": True,
        "brief": brief_out,
        "brief_truncated": truncated,
        "used_count": result.get("used_count"),
        "last_brief_at": result.get("last_brief_at"),
        "mode": result.get("mode"),
        "brief_system_prompt_source": result.get("brief_system_prompt_source"),
        "hint": (
            "合并简报的正文由**独立一次**模型请求生成，system 已使用面板「简报 System Prompt」"
            "（存于数据库 app_kv.ai_brief_system_prompt；未保存则用内置默认）。"
            "当前外层对话的 system 只影响你如何向用户转述本 JSON。"
        ),
    }
    if result.get("mail_filter") is not None:
        payload["mail_filter"] = result.get("mail_filter")
    if result.get("email_ids") is not None:
        payload["email_ids"] = result.get("email_ids")
    return json.dumps(payload, ensure_ascii=False)


def run_chat_tool(
    conn: Any,
    cfg: Any,
    name: str,
    arguments_json: str,
    *,
    get_email_by_id_fn: Callable[[Any, int], dict[str, Any] | None],
    resolve_brief_params_fn: Callable[[Any, dict[str, Any]], tuple[int, int, str]],
    resolve_imap_params_fn: Callable[[Any, dict[str, Any]], tuple[int, int]],
    run_email_brief_fn: Callable[..., dict[str, Any]],
    run_email_brief_imap_fn: Callable[..., dict[str, Any]],
    run_set_state_fn: Callable[[Any, dict[str, Any]], dict[str, Any]],
    run_create_calendar_proposal_fn: Callable[[Any, dict[str, Any]], dict[str, Any]],
    run_confirm_calendar_proposal_fn: Callable[[Any, dict[str, Any]], dict[str, Any]],
    run_prepare_calendar_changes_fn: Callable[[Any, dict[str, Any]], dict[str, Any]],
    run_confirm_calendar_changes_fn: Callable[[Any, dict[str, Any]], dict[str, Any]],
    run_find_calendar_events_fn: Callable[[Any, dict[str, Any]], dict[str, Any]],
    run_set_calendar_selected_fn: Callable[[Any, dict[str, Any]], dict[str, Any]],
) -> str:
    try:
        args = json.loads(arguments_json or "{}")
    except json.JSONDecodeError:
        return json.dumps({"ok": False, "error": "工具参数不是合法 JSON"}, ensure_ascii=False)

    if name == CHAT_TOOL_FETCH_EMAIL:
        eid = args.get("email_id")
        if eid is None:
            return json.dumps({"ok": False, "error": "缺少 email_id"}, ensure_ascii=False)
        try:
            row = get_email_by_id_fn(conn, int(eid))
        except (TypeError, ValueError):
            return json.dumps({"ok": False, "error": "email_id 须为整数"}, ensure_ascii=False)
        if row is None:
            return json.dumps({"ok": False, "error": "邮件不存在", "email_id": eid}, ensure_ascii=False)
        body = (row.get("body_text") or "").strip()
        max_len = 80000
        if len(body) > max_len:
            body = body[:max_len] + "\n…[正文已截断]"
        payload = {
            "ok": True,
            "email_id": row["id"],
            "subject": row.get("subject"),
            "from_display": row.get("from_display") or row.get("from_addr"),
            "from_addr": row.get("from_addr"),
            "to_addrs": row.get("to_addrs"),
            "date_iso": row.get("date_iso"),
            "fetched_at": row.get("fetched_at"),
            "body_text": body or "（无正文）",
        }
        return json.dumps(payload, ensure_ascii=False)

    if name == CHAT_TOOL_GENERATE_BRIEF:
        limit, mbe, mail_filter = resolve_brief_params_fn(conn, args)
        r = run_email_brief_fn(conn, cfg, limit=limit, max_body_each=mbe, mail_filter=mail_filter)
        return _brief_result_to_tool_json(r)

    if name == CHAT_TOOL_BRIEF_IMAP_UNREAD:
        max_em, mbe = resolve_imap_params_fn(conn, args)
        r = run_email_brief_imap_fn(conn, cfg, max_emails=max_em, max_body_each=mbe)
        return _brief_result_to_tool_json(r)

    if name == CHAT_TOOL_SET_EMAILS_READ_STATE:
        return json.dumps(run_set_state_fn(conn, args), ensure_ascii=False)

    if name == CHAT_TOOL_CREATE_CALENDAR_PROPOSAL:
        return json.dumps(run_create_calendar_proposal_fn(conn, args), ensure_ascii=False)

    if name == CHAT_TOOL_CONFIRM_CALENDAR_PROPOSAL:
        return json.dumps(run_confirm_calendar_proposal_fn(conn, args), ensure_ascii=False)

    if name == CHAT_TOOL_PREPARE_CALENDAR_CHANGES:
        return json.dumps(run_prepare_calendar_changes_fn(conn, args), ensure_ascii=False)

    if name == CHAT_TOOL_CONFIRM_CALENDAR_CHANGES:
        return json.dumps(run_confirm_calendar_changes_fn(conn, args), ensure_ascii=False)

    if name == CHAT_TOOL_FIND_CALENDAR_EVENTS:
        return json.dumps(run_find_calendar_events_fn(conn, args), ensure_ascii=False)

    if name == CHAT_TOOL_SET_CALENDAR_SELECTED_STATE:
        return json.dumps(run_set_calendar_selected_fn(conn, args), ensure_ascii=False)

    return json.dumps({"ok": False, "error": f"未知工具: {name}"}, ensure_ascii=False)
