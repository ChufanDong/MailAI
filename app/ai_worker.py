"""
OpenAI 兼容 API（DeepSeek / 通义 / OpenAI 等）：将摘要 JSON 写入 emails.ai_summary。
Prompt / 模型 / Base URL 可由 Dashboard 写入 app_kv，或由 .env 提供默认值；API Key 仅来自 .env（AI_API_KEY）。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from openai import BadRequestError, OpenAI

from app.config import Settings, settings
from app.db import format_ai_context, get_email_by_id, kv_get, kv_set
from app.imap_sync import apply_emails_read_state_bulk
from app.services.brief_params_service import (
    resolve_chat_brief_tool_defaults as svc_resolve_chat_brief_tool_defaults,
    resolve_generate_brief_params as svc_resolve_generate_brief_params,
    resolve_imap_unread_params as svc_resolve_imap_unread_params,
)
from app.services import brief_service as brief_svc
from app.services.read_state_service import run_set_emails_read_state
from app.services.ai_controller_service import build_controller_prompt_block
from app.services.intent_router_service import (
    INTENT_CALENDAR_ADD,
    INTENT_CALENDAR_DELETE,
    INTENT_CALENDAR_QUERY,
    INTENT_CANCEL,
    INTENT_CONFIRM,
    route_intent,
)
from app.services.parameter_extractor_service import (
    extract_delete_keyword as svc_extract_delete_keyword,
    extract_delete_time_bucket as svc_extract_delete_time_bucket,
    extract_schedule_from_text as svc_extract_schedule_from_text,
)
from app.services.confirmation_service import (
    bind_proposals_for_confirmation,
    clear_bound_confirmation,
    get_bound_proposals,
)
from app.services.tool_executor_service import (
    execute_confirm_changes,
    execute_create_proposal,
    execute_prepare_changes,
)
from app.services.chat_tools_service import (
    CHAT_TOOL_FETCH_EMAIL,
    build_chat_tools,
    build_email_anchor_block,
    run_chat_tool as svc_run_chat_tool,
)
from app.services.memory_service import get_preference_snapshot
from app.services.calendar_service import (
    confirm_chat_calendar_change_batch,
    confirm_chat_calendar_proposal,
    create_chat_calendar_change_batch,
    create_chat_calendar_proposal,
    find_calendar_events,
    list_proposals,
    set_calendar_events_selected_state_bulk,
)
from app.tzutil import SYDNEY_TZ

KV_KEY_PROMPT = "ai_system_prompt"
KV_KEY_MODEL = "ai_model"
KV_KEY_BASE = "ai_base_url"

KV_KEY_BRIEF_PROMPT = "ai_brief_system_prompt"
KV_KEY_BRIEF_LAST = "ai_last_brief_text"
KV_KEY_BRIEF_AT = "ai_last_brief_at"
KV_KEY_BRIEF_COUNT = "ai_last_brief_count"

KV_KEY_CHAT_SYSTEM = "ai_chat_system_prompt"
KV_KEY_CHAT_DEEP = "ai_chat_deep_prompt"
KV_KEY_CHAT_DEFAULT_BRIEF_LIMIT = "ai_chat_default_brief_limit"
KV_KEY_CHAT_DEFAULT_MAIL_FILTER = "ai_chat_default_mail_filter"

DEFAULT_CHAT_BRIEF_TOOL_LIMIT = 10
DEFAULT_CHAT_BRIEF_TOOL_MAIL_FILTER = "all"

DEFAULT_SYSTEM_PROMPT = """你是一个专为极度忙碌的高管服务的中文 AI 邮件秘书。
请提取核心业务指令及活动，并严格以 JSON 格式输出。
格式如下：
{
  "sender_title": "发件人身份",
  "core_intent": "核心目的",
  "action_required": "必须执行的动作及确切日期",
  "action_url": "执行动作的直接链接URL",
  "events_and_perks": [{"event_name": "活动名称", "highlights": "亮点", "event_url": "链接"}],
  "urgency_score": 1,
  "suggested_reply": "无"
}
"""

DEFAULT_BRIEF_SYSTEM_PROMPT = """你是邮件简报助手。用户会提供若干封邮件的元数据与正文摘录（通常按入库时间从新到旧）；每条可能含「本地状态: 已读/未读」。
请输出一份简洁的中文简报，要求：
- 使用 Markdown（## / ### 标题、有序或无序列表）
- 归纳紧急事项、待办、截止日期与需回复的人
- 若用户或任务明确要求只处理未读或只处理已读，只归纳符合该条件的条目（输入已按筛选给出时勿混入另一类）
- 若某条提供了「单封 AI 摘要」JSON，可提炼其中要点，不必重复全文
- 篇幅适中，方便高管快速扫读
- 引用具体某封邮件时请附带锚点 [ID: 数字]，与输入里「数据库 id=」一致，便于用户在对话里追问时定位
"""

DEFAULT_CHAT_SYSTEM_PROMPT = """你是 ReadMailForMe 里的通用对话助手。用户可能在讨论邮件、待办或任意问题。
请简洁、准确，优先使用与用户一致的语言（多为中文）。需要时分条说明。
无论你如何设定人设，都必须遵守系统在【工具与意图】中的规则（该段由服务端附加，与当前启用的工具一致）。"""

CHAT_TOOL_INSTRUCTIONS_BLOCK = """【工具与意图】（与服务端注册的 tools 名称、参数一致）
- **generate_email_brief**（本地库合并简报）：参数 **limit**（1–30）、**mail_filter**（all / unread / read）。**何时取值**：
  - 若上方「对话人设」段落与「当前用户消息及此前对话轮次」**均未**对简报范围提出「未读/已读」或「最近/近 N 封」等限定，则调用本工具时 **limit** 与 **mail_filter** **必须**采用紧随本说明之后的【简报工具 · Dashboard 默认】中的数值（该段由用户在 Dashboard 配置）。**服务端规则**：若你在工具调用里**省略** limit 或 mail_filter（或传 null），服务器会用该 Dashboard 默认补全，**不会**默认成「全部+10 封」。
  - 若**任一处已明确**范围（例如用户说「最近5封」「只要未读」；或「对话人设」中写明长期规则如「简报只关心未读」），则**必须**按该明确要求设置 limit / mail_filter，**禁止**套用【Dashboard 默认】。
  - **mail_filter** 含义：all=不限已读未读；unread=仅本地 imap_seen=0（与收件箱「未读」一致）；read=仅已读。筛选后再按入库时间取最近 limit 封（若实际不足 N 封则有多少算多少）。
  - 若工具返回 **ok: false**（例如没有未读），必须阅读其中的 **error** 与 **assistant_hint**，向用户如实说明，**禁止**编造简报。
  - 可选 max_body_each（500–16000，默认 3500）。简报会写入本地与网页「简报输出」。
- 用户要「从 IMAP 信箱**实时**拉当前文件夹里服务器未读」：调用 **generate_email_brief_imap_unread**。参数 max_emails（1–30）。需已配置 IMAP。若只需与界面一致的**本地**未读，优先 **generate_email_brief** + mail_filter=unread（并遵守上条「何时用 Dashboard 默认」规则）。
- 用户追问某封邮件细节：调用 **fetch_email_fulltext**，参数 email_id（见下方【邮件索引】的 [ID: n]）。**不会**因拉全文而自动改已读/未读。
- **set_emails_read_state**：**仅当用户明确指令时**调用（例如「把 12 和 15 标已读」「刚才简报里的邮件都标成未读」）。参数 **ids**（整数数组，邮件主键）、**read**（true=已读，false=未读）。合并简报成功时，工具 JSON 会含 **email_ids** 列出本次纳入简报的邮件，便于用户指认「简报里那些」。拉全文、生成简报、Dashboard 单封/批量摘要**均不会**自动改已读/未读；须由用户开口并由你调用本工具执行。
- 当用户表达“帮我安排进日程表/加入日程”时：先调用 **create_calendar_proposal** 创建待确认提案，并先询问用户是否确认。只有用户在后续消息里明确同意（如“确认/是/同意”）时，才可调用 **confirm_calendar_proposal** 且 confirm=true 执行写入。若用户拒绝或取消，则 confirm=false。
- 对 1 条或多条创建/删除请求，优先使用 **prepare_calendar_changes** 生成待确认批量提案，并向用户展示 affected_preview。仅在用户明确确认后，再调用 **confirm_calendar_changes**（confirm=true）执行；否则 confirm=false 取消。
- 当用户要“取消/删除某日程”但没有给 event_id 时，先调用 **find_calendar_events** 根据关键词与可选日期找候选 event_id，再向用户确认具体要删哪条；确认后再走 prepare/confirm 的删除流程。
- 当用户要求“只处理已选中的日程”时，调用 **find_calendar_events** 并传 selected_only=true；当用户明确要求“选中/取消选中某些日程”时，调用 **set_calendar_events_selected_state**（ids + selected）。
- 当用户在询问信息（如“今天有什么日程”“有几封未读”）时，先查数据库再回答；不要凭记忆或想象给出数量/状态结论。

工具返回为 role=tool 的 JSON。若有 brief 字段，请用自然语言向用户总结要点，勿整段堆砌 JSON/XML。

禁止在回复正文里手写 <｜DSML｜、<|DSML| 或 XML 形式的伪工具调用；必须通过接口的 tools 调用上述函数。"""

CONTROLLER_PROTOCOL_BLOCK = build_controller_prompt_block()

DEFAULT_CHAT_DEEP_PROMPT = """你是一个高级数据情报分析师。
刚才用户对某封特定的「活动/简报类」邮件产生了兴趣。我已经为你调取了该邮件的完整原始文本。
请逐字扫描，并输出一份极度详尽、结构化、可直接执行的活动清单。

【处理规则】：

不要遗漏任何一个活动、讲座、比赛或社交聚会。

剥离所有的客套话，只提取「What, When, Where, How」。

如果包含超链接/报名入口，必须将其以 Markdown 格式 [点击这里](URL) 附在对应活动的末尾。

【输出格式要求】：
针对邮件中的每一个独立活动，严格按照以下卡片形式输出：

📌 [活动名称]

📅 时间： [提取具体日期和几点，尽量转换为中文格式]

📍 地点： [物理地点或 Online/Teams]

🎯 核心亮点： [一句话说明为什么值得去，比如：免费披萨、结识行业大佬、奖金 $500]

📝 参与方式： [是直接去，还是需要提前报名？附上 Markdown 报名链接]

--- (活动之间用分割线隔开)

如果邮件内包含一些通用的新闻或无用的鸡汤，请在最后加一段：
🗑️ 其他杂项过滤： [用一句话概括过滤掉的废话内容，让用户安心]。"""


def resolve_chat_system_prompt(conn: Any) -> str:
    v = (kv_get(conn, KV_KEY_CHAT_SYSTEM) or "").strip()
    return v if v else DEFAULT_CHAT_SYSTEM_PROMPT


def resolve_chat_deep_prompt(conn: Any) -> str:
    v = (kv_get(conn, KV_KEY_CHAT_DEEP) or "").strip()
    return v if v else DEFAULT_CHAT_DEEP_PROMPT


def resolve_chat_brief_tool_defaults(conn: Any) -> tuple[int, str]:
    """对话里 generate_email_brief 的 Dashboard 默认：limit 与 mail_filter。"""
    return svc_resolve_chat_brief_tool_defaults(
        conn,
        kv_get,
        limit_key=KV_KEY_CHAT_DEFAULT_BRIEF_LIMIT,
        filter_key=KV_KEY_CHAT_DEFAULT_MAIL_FILTER,
        default_limit=DEFAULT_CHAT_BRIEF_TOOL_LIMIT,
        default_filter=DEFAULT_CHAT_BRIEF_TOOL_MAIL_FILTER,
    )


def resolve_chat_tool_generate_brief_params(conn: Any, args: dict[str, Any]) -> tuple[int, int, str]:
    """
    解析对话工具 generate_email_brief 的参数。
    对省略或 JSON null 的 limit / mail_filter 使用 Dashboard 默认，避免误用硬编码 all+10 导致
    「用户要未读、模型却未传 mail_filter」时仍按「全部最近 N 封」取信。
    """
    def_lim, def_mf = resolve_chat_brief_tool_defaults(conn)
    return svc_resolve_generate_brief_params(
        args,
        default_limit=def_lim,
        default_filter=def_mf,
    )


def resolve_chat_tool_imap_unread_params(conn: Any, args: dict[str, Any]) -> tuple[int, int]:
    """省略的 max_emails 使用 Dashboard 的默认 limit（与本地简报默认封数一致）。"""
    def_lim, _ = resolve_chat_brief_tool_defaults(conn)
    return svc_resolve_imap_unread_params(args, default_limit=def_lim)


def chat_brief_dashboard_defaults_block(conn: Any) -> str:
    lim, mf = resolve_chat_brief_tool_defaults(conn)
    mf_zh = {
        "all": "不限已读/未读（在全部邮件中取最近 limit 封）",
        "unread": "仅本地未读（imap_seen=0）",
        "read": "仅已读",
    }.get(mf, mf)
    return (
        "【简报工具 · Dashboard 默认】\n"
        "下列数值**仅当**上文【工具与意图】中「何时取值」的第一种情况成立时使用"
        "（即「对话人设」与「用户消息及对话上文」均未限定未读/已读或最近几封）。\n"
        f"- mail_filter = **{mf}**（{mf_zh}）\n"
        f"- limit = **{lim}**\n"
        "调用 generate_email_brief 时请传入与上述一致的 mail_filter、limit（除非已按第二种情况改为用户指定值）。"
    )


def get_chat_settings(conn: Any) -> dict[str, Any]:
    lim, mf = resolve_chat_brief_tool_defaults(conn)
    return {
        "chat_system_prompt": resolve_chat_system_prompt(conn),
        "chat_deep_prompt": resolve_chat_deep_prompt(conn),
        "chat_default_brief_limit": lim,
        "chat_default_mail_filter": mf,
    }


def sydney_now_hour_floor() -> datetime:
    """悉尼本地时间，分钟秒归零（精确到整点小时）。"""
    now = datetime.now(SYDNEY_TZ)
    return now.replace(minute=0, second=0, microsecond=0)


def time_context_prefix_for_prompt() -> str:
    """DeepSeek 等模型无实时时钟，每次请求在 system 前附加悉尼当前整点。"""
    t = sydney_now_hour_floor()
    iso = t.strftime("%Y-%m-%d %H:%M")
    zh = t.strftime("%Y年%m月%d日 %H时整")
    return (
        f"【当前参考时刻｜澳大利亚悉尼 Timezone=Australia/Sydney】\n"
        f"此刻按悉尼本地时间、精确到整点小时为：{iso}（{zh}）。\n"
        f"你无法联网获取实时时间，请以以上时刻为准判断「今天」「本周」「是否已过期」等。\n"
    )


def augment_system_prompt_with_time(system_prompt: str) -> str:
    return f"{time_context_prefix_for_prompt()}\n---\n\n{system_prompt.strip()}"


def resolve_ai_config(conn: Any, cfg: Settings) -> dict[str, Any]:
    """合并 app_kv 与 .env：KV 优先（非空时覆盖默认）。"""
    p = kv_get(conn, KV_KEY_PROMPT)
    m = kv_get(conn, KV_KEY_MODEL)
    b = kv_get(conn, KV_KEY_BASE)
    prompt = (p or "").strip()
    if not prompt:
        prompt = DEFAULT_SYSTEM_PROMPT
    model = (m or "").strip() or cfg.ai_model
    base_url = (b or "").strip() or cfg.ai_base_url
    api_key = (cfg.ai_api_key or "").strip()
    return {
        "system_prompt": prompt,
        "model": model,
        "base_url": base_url,
        "api_key": api_key,
    }


def make_client(api_key: str, base_url: str) -> OpenAI:
    kw: dict[str, Any] = {"api_key": api_key}
    if base_url:
        kw["base_url"] = base_url.rstrip("/")
    return OpenAI(**kw)


def summarize_email_row(
    row: dict[str, Any],
    client: OpenAI,
    system_prompt: str,
    model: str,
) -> str:
    user_content = format_ai_context(row)
    messages = [
        {"role": "system", "content": augment_system_prompt_with_time(system_prompt)},
        {"role": "user", "content": f"请处理以下邮件：\n{user_content}"},
    ]
    common: dict[str, Any] = {"model": model, "messages": messages}
    try:
        resp = client.chat.completions.create(
            **common,
            response_format={"type": "json_object"},
        )
    except BadRequestError:
        resp = client.chat.completions.create(**common)
    return (resp.choices[0].message.content or "").strip()


def run_summarize_email_id(
    conn: Any,
    email_id: int,
    cfg: Settings | None = None,
) -> dict[str, Any]:
    cfg = cfg or settings
    row = get_email_by_id(conn, email_id)
    if row is None:
        return {"ok": False, "error": "邮件不存在"}
    conf = resolve_ai_config(conn, cfg)
    if not conf["api_key"]:
        return {"ok": False, "error": "未配置 AI_API_KEY（请在项目根目录 .env 中设置）"}
    if not (row.get("body_text") or "").strip():
        return {"ok": False, "error": "该邮件无正文，无法摘要"}
    try:
        client = make_client(conf["api_key"], conf["base_url"])
        text = summarize_email_row(row, client, conf["system_prompt"], conf["model"])
        conn.execute("UPDATE emails SET ai_summary = ? WHERE id = ?", (text, email_id))
        conn.commit()
        return {"ok": True, "email_id": email_id, "ai_summary": text}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def process_pending_emails(
    conn: Any,
    cfg: Settings | None = None,
    limit: int = 10,
) -> dict[str, Any]:
    cfg = cfg or settings
    conf = resolve_ai_config(conn, cfg)
    if not conf["api_key"]:
        return {"ok": False, "error": "未配置 AI_API_KEY", "processed": 0, "errors": []}
    cur = conn.execute(
        """
        SELECT id FROM emails
        WHERE (ai_summary IS NULL OR trim(ai_summary) = '')
          AND body_text IS NOT NULL AND trim(body_text) != ''
        ORDER BY fetched_at ASC
        LIMIT ?
        """,
        (limit,),
    )
    ids = [r[0] for r in cur.fetchall()]
    if not ids:
        return {"ok": True, "processed": 0, "errors": [], "message": "没有待摘要的邮件"}

    client = make_client(conf["api_key"], conf["base_url"])
    processed = 0
    errors: list[str] = []
    for eid in ids:
        row = get_email_by_id(conn, eid)
        if not row:
            continue
        try:
            text = summarize_email_row(row, client, conf["system_prompt"], conf["model"])
            conn.execute("UPDATE emails SET ai_summary = ? WHERE id = ?", (text, eid))
            conn.commit()
            processed += 1
        except Exception as e:
            errors.append(f"id={eid}: {e!s}")
    return {
        "ok": len(errors) == 0,
        "processed": processed,
        "errors": errors,
    }


def resolve_brief_system_prompt(conn: Any) -> str:
    return brief_svc.resolve_brief_system_prompt(
        conn,
        kv_get_fn=kv_get,
        key_brief_prompt=KV_KEY_BRIEF_PROMPT,
        default_brief_prompt=DEFAULT_BRIEF_SYSTEM_PROMPT,
    )


def get_brief_panel_state(conn: Any) -> dict[str, Any]:
    return brief_svc.get_brief_panel_state(
        conn,
        kv_get_fn=kv_get,
        key_brief_prompt=KV_KEY_BRIEF_PROMPT,
        key_brief_last=KV_KEY_BRIEF_LAST,
        key_brief_at=KV_KEY_BRIEF_AT,
        key_brief_count=KV_KEY_BRIEF_COUNT,
        default_brief_prompt=DEFAULT_BRIEF_SYSTEM_PROMPT,
    )


def run_email_brief(
    conn: Any,
    cfg: Settings | None = None,
    *,
    limit: int = 10,
    max_body_each: int = 3500,
    mail_filter: str = "all",
) -> dict[str, Any]:
    return brief_svc.run_email_brief(
        conn,
        cfg or settings,
        limit=limit,
        max_body_each=max_body_each,
        mail_filter=mail_filter,
        resolve_ai_config_fn=resolve_ai_config,
        make_client_fn=make_client,
        augment_prompt_fn=augment_system_prompt_with_time,
        kv_get_fn=kv_get,
        kv_set_fn=kv_set,
        key_brief_prompt=KV_KEY_BRIEF_PROMPT,
        key_brief_last=KV_KEY_BRIEF_LAST,
        key_brief_at=KV_KEY_BRIEF_AT,
        key_brief_count=KV_KEY_BRIEF_COUNT,
        default_brief_prompt=DEFAULT_BRIEF_SYSTEM_PROMPT,
    )


def run_email_brief_from_imap_unread(
    conn: Any,
    cfg: Settings | None = None,
    *,
    max_emails: int = 30,
    max_body_each: int = 3500,
) -> dict[str, Any]:
    return brief_svc.run_email_brief_from_imap_unread(
        conn,
        cfg or settings,
        max_emails=max_emails,
        max_body_each=max_body_each,
        resolve_ai_config_fn=resolve_ai_config,
        make_client_fn=make_client,
        augment_prompt_fn=augment_system_prompt_with_time,
        kv_get_fn=kv_get,
        kv_set_fn=kv_set,
        key_brief_prompt=KV_KEY_BRIEF_PROMPT,
        key_brief_last=KV_KEY_BRIEF_LAST,
        key_brief_at=KV_KEY_BRIEF_AT,
        key_brief_count=KV_KEY_BRIEF_COUNT,
        default_brief_prompt=DEFAULT_BRIEF_SYSTEM_PROMPT,
    )


CHAT_TOOLS: list[dict[str, Any]] = build_chat_tools()


def _run_chat_tool(conn: Any, cfg: Settings, name: str, arguments_json: str) -> str:
    def _to_bool_arg(v: Any) -> bool:
        if isinstance(v, bool):
            return v
        if isinstance(v, str):
            s = v.strip().lower()
            if s in ("true", "1", "yes", "y", "是", "确认", "同意"):
                return True
            if s in ("false", "0", "no", "n", "否", "取消", "不同意"):
                return False
        return bool(v)

    def _create_calendar(_conn: Any, _args: dict[str, Any]) -> dict[str, Any]:
        return create_chat_calendar_proposal(
            _conn,
            title=str(_args.get("title") or ""),
            start_iso=str(_args.get("start_iso") or ""),
            detail=_args.get("detail"),
            end_iso=_args.get("end_iso"),
            timezone=_args.get("timezone") or "Australia/Sydney",
            action_id=_args.get("action_id"),
        )

    def _confirm_calendar(_conn: Any, _args: dict[str, Any]) -> dict[str, Any]:
        pid = _args.get("proposal_id")
        if pid is None:
            return {"ok": False, "error": "缺少 proposal_id"}
        try:
            pid_i = int(pid)
        except (TypeError, ValueError):
            return {"ok": False, "error": "proposal_id 须为整数"}
        return confirm_chat_calendar_proposal(
            _conn,
            proposal_id=pid_i,
            confirm=_to_bool_arg(_args.get("confirm")),
        )

    def _prepare_calendar_changes(_conn: Any, _args: dict[str, Any]) -> dict[str, Any]:
        return create_chat_calendar_change_batch(
            _conn,
            operations=_args.get("operations") or [],
        )

    def _confirm_calendar_changes(_conn: Any, _args: dict[str, Any]) -> dict[str, Any]:
        return confirm_chat_calendar_change_batch(
            _conn,
            proposal_ids=_args.get("proposal_ids") or [],
            confirm=_to_bool_arg(_args.get("confirm")),
        )

    def _find_calendar_events(_conn: Any, _args: dict[str, Any]) -> dict[str, Any]:
        return find_calendar_events(
            _conn,
            keyword=_args.get("keyword"),
            date_key=_args.get("date_key"),
            limit=_args.get("limit") or 30,
            selected_only=_to_bool_arg(_args.get("selected_only")),
        )

    def _set_calendar_selected(_conn: Any, _args: dict[str, Any]) -> dict[str, Any]:
        return set_calendar_events_selected_state_bulk(
            _conn,
            ids=_args.get("ids") or [],
            selected=_to_bool_arg(_args.get("selected")),
        )

    return svc_run_chat_tool(
        conn,
        cfg,
        name,
        arguments_json,
        get_email_by_id_fn=get_email_by_id,
        resolve_brief_params_fn=resolve_chat_tool_generate_brief_params,
        resolve_imap_params_fn=resolve_chat_tool_imap_unread_params,
        run_email_brief_fn=run_email_brief,
        run_email_brief_imap_fn=run_email_brief_from_imap_unread,
        run_set_state_fn=lambda _conn, _args: run_set_emails_read_state(
            _conn, _args, apply_bulk_fn=apply_emails_read_state_bulk
        ),
        run_create_calendar_proposal_fn=_create_calendar,
        run_confirm_calendar_proposal_fn=_confirm_calendar,
        run_prepare_calendar_changes_fn=_prepare_calendar_changes,
        run_confirm_calendar_changes_fn=_confirm_calendar_changes,
        run_find_calendar_events_fn=_find_calendar_events,
        run_set_calendar_selected_fn=_set_calendar_selected,
    )


def _normalize_dsml_pipes(text: str) -> str:
    return text.replace("\uFF5C", "|")


def _strip_dsml_blocks(text: str) -> str:
    if not text or "DSML" not in text:
        return text.strip()
    t = _normalize_dsml_pipes(text)
    t = re.sub(
        r"<\|DSML\|\s*function_calls\s*>.*?</\|DSML\|\s*function_calls\s*>",
        "",
        t,
        flags=re.DOTALL | re.IGNORECASE,
    )
    t = re.sub(
        r"<\|DSML\|\s*invoke\b[^>]*>.*?</\|DSML\|\s*invoke\s*>",
        "",
        t,
        flags=re.DOTALL | re.IGNORECASE,
    )
    return t.strip()


def _parse_dsml_invokes(content: str) -> list[tuple[str, dict[str, Any]]]:
    if not content:
        return []
    if "DSML" not in content and "invoke" not in content.lower():
        return []
    t = _normalize_dsml_pipes(content)
    out: list[tuple[str, dict[str, Any]]] = []
    invoke_re = re.compile(
        r"<\|DSML\|\s*invoke\s+name\s*=\s*[\"']([^\"']+)[\"']\s*>(.*?)</\|DSML\|\s*invoke\s*>",
        re.DOTALL | re.IGNORECASE,
    )
    param_re = re.compile(
        r"<\|DSML\|\s*parameter\s+name\s*=\s*[\"']([^\"']+)[\"'][^>]*>([^<]*)</\|DSML\|\s*parameter\s*>",
        re.IGNORECASE,
    )
    for im in invoke_re.finditer(t):
        fname = (im.group(1) or "").strip()
        body = im.group(2) or ""
        params: dict[str, Any] = {}
        for pm in param_re.finditer(body):
            key = (pm.group(1) or "").strip()
            val = (pm.group(2) or "").strip()
            if key == "email_id":
                try:
                    params[key] = int(val)
                except ValueError:
                    params[key] = val
            elif key in ("limit", "max_emails", "max_body_each"):
                try:
                    params[key] = int(val)
                except ValueError:
                    params[key] = val
            else:
                params[key] = val
        if fname:
            out.append((fname, params))
    return out


def _assistant_message_to_api_dict(msg: Any) -> dict[str, Any]:
    tool_calls = getattr(msg, "tool_calls", None)
    c = msg.content
    if tool_calls:
        return {
            "role": "assistant",
            "content": c if (c and str(c).strip()) else None,
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments or "{}"},
                }
                for tc in tool_calls
            ],
        }
    return {"role": "assistant", "content": (c or "").strip() or ""}


def _is_confirm_text(text: str) -> bool:
    s = (text or "").strip().lower()
    if not s:
        return False
    confirms = {"确认", "是", "好的", "同意", "确认执行", "ok", "yes", "y", "true"}
    if s in confirms:
        return True
    return ("确认" in s and len(s) <= 16)


def _is_delete_intent(text: str) -> bool:
    s = (text or "").strip().lower()
    if not s:
        return False
    return any(k in s for k in ("取消", "删除", "删掉", "去掉", "remove", "cancel", "delete"))


def _is_cancel_text(text: str) -> bool:
    s = (text or "").strip().lower()
    if not s:
        return False
    return s in {"取消", "不用了", "不需要", "算了", "no", "n", "cancel", "false"}


def _is_add_calendar_intent(text: str) -> bool:
    s = (text or "").strip().lower()
    if not s:
        return False
    return any(
        k in s
        for k in (
            "添加进日程",
            "加入日程",
            "安排进日程",
            "添加到日程",
            "加到日程",
            "加进日程",
            "新建日程",
            "创建日程",
            "记到日程",
            "记一下日程",
            "加入日历",
            "添加到日历",
            "add to calendar",
        )
    )


def _cn_num_to_int(token: str) -> int | None:
    t = (token or "").strip()
    if not t:
        return None
    if t.isdigit():
        return int(t)
    m = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
    if t == "十":
        return 10
    if t.startswith("十") and len(t) == 2 and t[1] in m:
        return 10 + m[t[1]]
    if t.endswith("十") and len(t) == 2 and t[0] in m:
        return m[t[0]] * 10
    if len(t) == 3 and t[1] == "十" and t[0] in m and t[2] in m:
        return m[t[0]] * 10 + m[t[2]]
    return None


def _extract_schedule_from_text(text: str) -> dict[str, Any] | None:
    s = (text or "").strip()
    if not s:
        return None
    m = re.search(r"(今天|今日)?\s*(上午|下午|晚上|今晚|早上)?\s*([0-9一二三四五六七八九十两]{1,3})点(?:\s*([0-9]{1,2})分?)?\s*(.*)", s)
    period = ""
    hour_raw = ""
    minute_raw = "0"
    tail = ""
    if m:
        period = (m.group(2) or "").strip()
        hour_raw = m.group(3) or ""
        minute_raw = m.group(4) or "0"
        tail = (m.group(5) or "").strip()
    else:
        # 兼容乱序句式：如“今天上我我要去超市 十点 加入日程”
        tm = re.search(r"(上午|下午|晚上|今晚|早上)?\s*([0-9一二三四五六七八九十两]{1,3})点(?:\s*([0-9]{1,2})分?)?", s)
        if not tm:
            return None
        period = (tm.group(1) or "").strip()
        hour_raw = tm.group(2) or ""
        minute_raw = tm.group(3) or "0"
        tail = s
    hour = _cn_num_to_int(hour_raw)
    if hour is None:
        return None
    minute = int(minute_raw) if minute_raw.isdigit() else 0
    if period in ("下午", "晚上", "今晚") and hour < 12:
        hour += 12
    title = tail or s
    title = re.sub(r"(今天|今日|上午|下午|晚上|今晚|早上|加入日程|添加进日程|安排进日程|添加到日程|加到日程)", " ", title)
    title = re.sub(r"([0-9一二三四五六七八九十两]{1,3})点(?:\s*[0-9]{1,2}分?)?", " ", title)
    title = re.sub(r"(我|我要|我想|请|帮我|一下)", " ", title)
    title = re.sub(r"\s+", " ", title).strip()
    if not title:
        title = "待办事项"
    date_key = datetime.now(SYDNEY_TZ).strftime("%Y-%m-%d")
    start_iso = f"{date_key}T{hour:02d}:{minute:02d}:00"
    return {"title": title, "start_iso": start_iso}


def _looks_like_schedule_statement(text: str) -> bool:
    s = (text or "").strip()
    if not s:
        return False
    if _is_delete_intent(s) or _is_confirm_text(s) or _is_cancel_text(s):
        return False
    # 有明确时间表达，且不是查询句，优先视为“新建事项”
    has_time = bool(re.search(r"([0-9一二三四五六七八九十两]{1,3})点", s))
    is_question = ("?" in s) or ("？" in s) or any(k in s for k in ("什么", "哪些", "多少", "查看", "列出"))
    return has_time and (not is_question)


def _find_recent_schedule_payload(messages: list[dict[str, Any]]) -> dict[str, Any] | None:
    for m in reversed(messages[-12:]):
        if m.get("role") != "user":
            continue
        c = str(m.get("content") or "").strip()
        if not c:
            continue
        if _is_confirm_text(c) or _is_add_calendar_intent(c):
            continue
        parsed = _extract_schedule_from_text(c)
        if parsed:
            return parsed
    return None


def _extract_delete_keyword(text: str) -> str:
    s = (text or "").strip()
    for w in ["今日的", "今天的", "今晚的", "今天", "今晚", "日程", "安排", "事件", "删除", "取消", "删掉", "把", "请", "帮我", "一下"]:
        s = s.replace(w, " ")
    s = re.sub(r"\s+", " ", s).strip()
    if not s:
        return ""
    # 取首段关键词，避免过长句子影响检索
    return s[:20]


def _normalize_delete_keyword(kw: str) -> str:
    s = (kw or "").strip()
    for w in [
        "那个",
        "这个",
        "的那个",
        "的一项",
        "的一条",
        "的",
        "去",
        "一下",
        "一个",
        "这条",
        "那条",
        "上午",
        "下午",
        "晚上",
        "早上",
        "所有",
        "全部",
        "都",
    ]:
        s = s.replace(w, " ")
    s = re.sub(r"\s+", " ", s).strip()
    return s[:20]


def _is_calendar_info_query(text: str) -> bool:
    s = (text or "").strip().lower()
    if not s:
        return False
    if _is_delete_intent(s) or _is_add_calendar_intent(s) or _is_confirm_text(s):
        return False
    has_calendar_word = any(k in s for k in ("日程", "行程", "日历", "calendar"))
    has_question_word = any(k in s for k in ("?", "？", "哪些", "什么", "多少", "查看", "看看", "列出"))
    has_today_word = any(k in s for k in ("今天", "今日", "今晚", "明天", "本周"))
    return has_calendar_word and (has_question_word or has_today_word)


def _delete_time_bucket(text: str) -> str | None:
    s = (text or "").strip().lower()
    if any(k in s for k in ("上午", "早上", "早晨", "am")):
        return "morning"
    if any(k in s for k in ("下午", "晚上", "今晚", "pm")):
        return "afternoon"
    return None


def _filter_events_by_time_bucket(items: list[dict[str, Any]], bucket: str | None) -> list[dict[str, Any]]:
    if not bucket:
        return items
    out: list[dict[str, Any]] = []
    for it in items:
        raw = str(it.get("start_iso") or "")
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            continue
        hour = int(dt.hour)
        if bucket == "morning" and hour < 12:
            out.append(it)
        elif bucket == "afternoon" and hour >= 12:
            out.append(it)
    return out


def _filter_events_by_keyword(items: list[dict[str, Any]], keyword: str | None) -> list[dict[str, Any]]:
    kw = _normalize_delete_keyword(keyword or "")
    if not kw:
        return items
    generic_tokens = {"所有", "全部", "都", "那个", "这个"}
    tokens = [t for t in re.split(r"\s+", kw) if t and t not in generic_tokens]
    if not tokens:
        return items
    out: list[dict[str, Any]] = []
    for it in items:
        title = str(it.get("title") or "")
        detail = str(it.get("detail") or "")
        hay = (title + " " + detail).lower()
        # 规则：任一 token 命中即可；兼容“去超市”匹配“去楼下超市”
        matched = any((tok.lower() in hay) for tok in tokens)
        if matched:
            out.append(it)
    return out


def _parse_today_hm_to_iso(hm_text: str) -> str | None:
    m = re.search(r"([0-9]{1,2}):([0-9]{2})", hm_text or "")
    if not m:
        return None
    hh = int(m.group(1))
    mm = int(m.group(2))
    if hh < 0 or hh > 23 or mm < 0 or mm > 59:
        return None
    today = datetime.now(SYDNEY_TZ).strftime("%Y-%m-%d")
    return f"{today}T{hh:02d}:{mm:02d}:00+10:00"


def _extract_batch_from_assistant_table(messages: list[dict[str, str]]) -> list[dict[str, Any]]:
    # 兼容多类表格：
    # | 🚗 | 去看车 | 今天 10:00 |
    # | 🚗 | 去看车 | 今天 10:00 - 11:00 |
    # | 🚗 09:00-10:00 | 洗车 | 说明 |
    for m in reversed(messages[-20:]):
        if m.get("role") != "assistant":
            continue
        content = str(m.get("content") or "")
        # 对“建议时间线/今日建议”也允许提取，支撑“按你的安排给我今天日程”
        if all(k not in content for k in ("待确认", "确认把", "建议时间线", "今日建议", "安排如下", "| 时间 |")):
            continue
        ops: list[dict[str, Any]] = []
        for line in content.splitlines():
            if "|" not in line:
                continue
            cols = [c.strip() for c in line.split("|")]
            if len(cols) < 3:
                continue
            # 去掉 markdown 强调和 emoji 噪声
            norm = [re.sub(r"\*+", "", c).strip() for c in cols]
            if any(x in "".join(norm) for x in ("---", "时间", "活动", "说明")):
                continue
            # 找到包含 HH:MM 的列作为时间列
            time_part = ""
            time_idx = -1
            for i, c in enumerate(norm):
                if re.search(r"[0-9]{1,2}:[0-9]{2}", c):
                    time_part = c
                    time_idx = i
                    break
            if not time_part:
                continue
            # 标题优先取时间列后一个，否则取首个非空非时间文本列
            title = ""
            if 0 <= time_idx + 1 < len(norm):
                cand = norm[time_idx + 1]
                if cand and not re.search(r"[0-9]{1,2}:[0-9]{2}", cand) and (not re.fullmatch(r"[0-9]+", cand)):
                    title = cand
            if not title:
                for c in norm:
                    if c and (not re.search(r"[0-9]{1,2}:[0-9]{2}", c)) and (not re.fullmatch(r"[0-9]+", c)) and c not in ("#", "事项", "活动", "时间", "说明"):
                        title = c
                        break
            title = re.sub(r"^[^A-Za-z0-9\u4e00-\u9fff]+", "", title).strip()
            if not title:
                continue
            start_iso = _parse_today_hm_to_iso(time_part.replace("–", "-"))
            if not start_iso:
                continue
            ops.append({"op": "create", "title": title, "start_iso": start_iso})
        if ops:
            return ops
    return []


def _extract_relative_anchor(text: str) -> tuple[str | None, str | None]:
    s = (text or "").strip()
    m1 = re.search(r"(.+?)之前", s)
    if m1:
        anchor = m1.group(1)
        anchor = re.sub(r"(今天|今日|日程|删除|把|的)", " ", anchor)
        anchor = re.sub(r"\s+", " ", anchor).strip()
        return ("before", anchor or None)
    m2 = re.search(r"(.+?)之后", s)
    if m2:
        anchor = m2.group(1)
        anchor = re.sub(r"(今天|今日|日程|删除|把|的)", " ", anchor)
        anchor = re.sub(r"\s+", " ", anchor).strip()
        return ("after", anchor or None)
    return (None, None)


def _is_mail_info_query(text: str) -> bool:
    s = (text or "").strip().lower()
    if not s:
        return False
    has_mail_word = any(k in s for k in ("邮件", "邮箱", "mail"))
    has_explicit_stat_word = any(k in s for k in ("多少", "统计", "总数", "数量", "有没有", "是否有"))
    has_state_word = any(k in s for k in ("未读", "已读"))
    has_count_word = any(k in s for k in ("几封",))
    has_brief_like_word = any(k in s for k in ("最近", "简报", "总结", "概览", "看下", "看看", "列一下"))
    out = has_mail_word and (
        (has_explicit_stat_word and (not has_brief_like_word))
        or (has_count_word and (not has_brief_like_word))
        or (has_state_word and any(k in s for k in ("有吗", "吗", "多少", "几封", "统计", "总数")) and (not has_brief_like_word))
    )
    return out


def _db_answer_calendar_info(conn: Any, user_text: str) -> str | None:
    s = (user_text or "").strip()
    date_key = None
    today = datetime.now(SYDNEY_TZ).strftime("%Y-%m-%d")
    if any(k in s for k in ("今天", "今日", "今晚")):
        date_key = today
    found = find_calendar_events(conn, keyword=None, date_key=date_key, limit=50)
    items = found.get("items") or []
    if date_key:
        if not items:
            return f"我帮你查过了，{date_key} 这一天目前没有安排。要不要我顺便看看明天或本周？"
        lines = [f"我帮你查到了，{date_key} 一共有 {len(items)} 项日程："]
        for it in items[:8]:
            start_iso = str(it.get("start_iso") or "")
            end_iso = str(it.get("end_iso") or "")
            sm = re.search(r"T([0-9]{2}:[0-9]{2})", start_iso)
            em = re.search(r"T([0-9]{2}:[0-9]{2})", end_iso)
            st = sm.group(1) if sm else ""
            et = em.group(1) if em else ""
            time_txt = f"{st}-{et}" if (st and et) else (f"{st} 起" if st else "时间待定")
            lines.append(f"- {it.get('title')}（{time_txt}）")
        if len(items) > 8:
            lines.append(f"- 还有 {len(items) - 8} 项，我可以继续展开给你。")
        lines.append("如果你愿意，我可以继续按“上午/下午”或关键词帮你筛一遍。")
        return "\n".join(lines)
    if not items:
        return "我帮你查过数据库了，目前还没有可用日程记录。你可以让我先按今天或本周创建一个清单。"
    return f"我帮你查到当前一共有 {len(items)} 项日程。你想看今天、本周，还是按关键词（比如“咨询会”）筛选？"


def _db_answer_mail_info(conn: Any, user_text: str) -> str | None:
    s = (user_text or "").strip()
    wants_unread = any(k in s for k in ("未读",))
    wants_read = any(k in s for k in ("已读",))
    cur_all = conn.execute("SELECT COUNT(1) FROM emails")
    total = int(cur_all.fetchone()[0])
    cur_unread = conn.execute("SELECT COUNT(1) FROM emails WHERE COALESCE(imap_seen, 0) = 0")
    unread = int(cur_unread.fetchone()[0])
    read = max(0, total - unread)
    if wants_unread and not wants_read:
        return f"我已查询数据库：当前未读邮件 {unread} 封。"
    if wants_read and not wants_unread:
        return f"我已查询数据库：当前已读邮件 {read} 封。"
    return f"我已查询数据库：邮件总数 {total}，未读 {unread}，已读 {read}。"


def _load_memory_preferences(conn: Any) -> dict[str, Any]:
    try:
        snap = get_preference_snapshot(conn)
        prefs = snap.get("preferences") if isinstance(snap, dict) else {}
        return prefs if isinstance(prefs, dict) else {}
    except Exception:
        return {}


def _apply_preference_to_start_iso(start_iso: str, prefs: dict[str, Any]) -> tuple[str, bool]:
    """根据长期偏好调整开始时间；当前支持 avoid_morning_meetings。"""
    raw = str(start_iso or "").strip()
    if not raw:
        return raw, False
    avoid_morning = bool(prefs.get("avoid_morning_meetings"))
    if not avoid_morning:
        return raw, False
    m = re.match(r"^([0-9]{4}-[0-9]{2}-[0-9]{2})T([0-9]{2}):([0-9]{2})(:[0-9]{2})?([+-][0-9]{2}:[0-9]{2}|Z)?$", raw)
    if not m:
        return raw, False
    date_key = m.group(1)
    hh = int(m.group(2))
    mm = int(m.group(3))
    sec = m.group(4) or ":00"
    tz = m.group(5) or ""
    if hh >= 12:
        return raw, False
    return f"{date_key}T12:{mm:02d}{sec}{tz}", True


def _apply_preference_to_ops(operations: list[dict[str, Any]], prefs: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    out: list[dict[str, Any]] = []
    adjusted = 0
    for op in operations:
        if not isinstance(op, dict):
            continue
        item = dict(op)
        if str(item.get("op") or "").strip().lower() == "create":
            new_iso, changed = _apply_preference_to_start_iso(str(item.get("start_iso") or ""), prefs)
            if changed:
                item["start_iso"] = new_iso
                adjusted += 1
        out.append(item)
    return out, adjusted


def _handle_calendar_fast_path(conn: Any, messages: list[dict[str, str]], last_user: str, *, scope: str) -> str | None:
    routed = route_intent(last_user)
    intent = routed.get("intent")
    prefs = _load_memory_preferences(conn)

    # 1) 确认/取消：统一走 confirmation layer 的绑定 IDs
    if intent == INTENT_CONFIRM:
        return "请使用下方确认按钮执行或取消，本轮不再接受文字“确认/取消”。"
    if intent == INTENT_CANCEL:
        return "请使用下方确认按钮执行或取消，本轮不再接受文字“确认/取消”。"

    # 2) 添加日程：仅显式添加意图触发
    if intent == INTENT_CALENDAR_ADD:
        inferred = svc_extract_schedule_from_text(last_user) or _find_recent_schedule_payload(messages)
        if not inferred:
            # 若用户是在“按你刚才的安排执行”，优先从最近 assistant 表格里恢复批量操作
            ops = _extract_batch_from_assistant_table(messages)
            if ops:
                ops, adjusted_n = _apply_preference_to_ops(ops, prefs)
                prep = execute_prepare_changes(
                    prepare_fn=create_chat_calendar_change_batch,
                    conn=conn,
                    operations=ops,
                )
                if prep.get("ok"):
                    pids = [int(x) for x in (prep.get("proposal_ids") or []) if x is not None]
                    if pids:
                        bind_proposals_for_confirmation(
                            conn,
                            scope=scope,
                            proposal_ids=pids,
                            title="batch_add_from_recent_plan",
                            ttl_minutes=30,
                        )
                    preview_items = list(prep.get("affected_preview") or [])
                    preview_items.sort(key=lambda x: str(x.get("start_iso") or ""))
                    lines = []
                    for it in preview_items:
                        start_iso = str(it.get("start_iso") or "")
                        hhmm = ""
                        m = re.search(r"T([0-9]{2}:[0-9]{2})", start_iso)
                        if m:
                            hhmm = m.group(1)
                        elif re.search(r"^[0-9]{2}:[0-9]{2}$", start_iso):
                            hhmm = start_iso
                        else:
                            hhmm = start_iso
                        lines.append(f"- {hhmm} · {it.get('title')}")
                    if lines:
                        tip = "\n（已按你的长期偏好“避免上午安排”自动调整时间）" if adjusted_n > 0 else ""
                        return "我已按你刚才的安排生成待确认日程：\n" + "\n".join(lines) + tip + "\n请使用下方确认按钮执行或取消。"
            return "我可以帮你加入日程。请补充时间和事项，比如：今天上午10点去超市。"
        adj_iso, changed = _apply_preference_to_start_iso(str(inferred.get("start_iso") or ""), prefs)
        if changed:
            inferred = {**inferred, "start_iso": adj_iso}
        created = execute_create_proposal(
            create_fn=lambda _conn, **kw: create_chat_calendar_proposal(
                _conn,
                title=kw["title"],
                start_iso=kw["start_iso"],
                detail=kw.get("detail"),
                end_iso=None,
                timezone="Australia/Sydney",
                action_id=None,
            ),
            conn=conn,
            title=str(inferred.get("title") or ""),
            start_iso=str(inferred.get("start_iso") or ""),
            detail=None,
        )
        if created.get("ok"):
            pid = created.get("proposal_id")
            if pid is not None:
                bind_proposals_for_confirmation(
                    conn,
                    scope=scope,
                    proposal_ids=[int(pid)],
                    title=str(inferred.get("title") or ""),
                    ttl_minutes=30,
                )
            return (
                f"我已先创建待确认提案：{inferred.get('title')} @ {inferred.get('start_iso')}。\n"
                + ("（已按你的长期偏好“避免上午安排”自动调整时间）\n" if changed else "")
                + "请使用下方确认按钮执行或取消。"
            )
        return f"创建日程提案失败：{created.get('error') or 'unknown error'}"

    # 3) 删除日程
    if intent == INTENT_CALENDAR_DELETE:
        kw = svc_extract_delete_keyword(last_user)
        bucket = svc_extract_delete_time_bucket(last_user)
        date_key = datetime.now(SYDNEY_TZ).strftime("%Y-%m-%d") if any(k in last_user for k in ("今天", "今日")) else None
        found = find_calendar_events(conn, keyword=None, date_key=date_key, limit=200)
        items = found.get("items") or []
        rel, anchor_kw = _extract_relative_anchor(last_user)
        if rel and anchor_kw:
            anchor_items = _filter_events_by_keyword(items, anchor_kw)
            anchor = anchor_items[0] if anchor_items else None
            if anchor:
                anchor_start = str(anchor.get("start_iso") or "")
                try:
                    anchor_dt = datetime.fromisoformat(anchor_start.replace("Z", "+00:00"))
                except ValueError:
                    anchor_dt = None
                if anchor_dt is not None:
                    filtered: list[dict[str, Any]] = []
                    for it in items:
                        try:
                            dt = datetime.fromisoformat(str(it.get("start_iso") or "").replace("Z", "+00:00"))
                        except ValueError:
                            continue
                        if rel == "before" and dt < anchor_dt:
                            filtered.append(it)
                        if rel == "after" and dt > anchor_dt:
                            filtered.append(it)
                    items = filtered
                    kw = ""  # 已按锚点相对筛选，不再做关键词二次过滤
        items = _filter_events_by_time_bucket(items, bucket)
        items = _filter_events_by_keyword(items, kw)
        if not items:
            return (
                f"我查过数据库了，但还没找到与“{kw or '该条件'}”匹配的日程，先没有执行删除。"
                "你可以再给我一个更具体的关键词或日期（比如 2026-04-28）。"
            )
        ops = [{"op": "delete", "event_id": int(it["event_id"])} for it in items if it.get("event_id") is not None]
        prep = execute_prepare_changes(
            prepare_fn=create_chat_calendar_change_batch,
            conn=conn,
            operations=ops,
        )
        if not prep.get("ok"):
            return f"准备删除提案失败：{prep.get('error') or 'unknown error'}"
        pids = [int(x) for x in (prep.get("proposal_ids") or []) if x is not None]
        if pids:
            bind_proposals_for_confirmation(
                conn,
                scope=scope,
                proposal_ids=pids,
                title="删除日程",
                ttl_minutes=30,
            )
        lines = []
        for it in prep.get("affected_preview") or []:
            lines.append(f"- [event_id={it.get('event_id')}] {it.get('title')} @ {it.get('start_iso')}")
        return "我帮你找到了将受影响的日程，请确认是否执行删除：\n" + "\n".join(lines) + "\n请使用下方确认按钮执行或取消。"

    # 4) 日程查询
    if intent == INTENT_CALENDAR_QUERY:
        return _db_answer_calendar_info(conn, last_user)

    return None


def run_chat_completion(
    conn: Any,
    cfg: Settings | None,
    messages: list[dict[str, str]],
    *,
    scope: str = "web_shared",
) -> dict[str, Any]:
    cfg = cfg or settings
    conf = resolve_ai_config(conn, cfg)
    if not conf["api_key"]:
        return {"ok": False, "error": "未配置 AI_API_KEY（请在 .env 中设置）"}

    chat_sys = resolve_chat_system_prompt(conn)
    deep_sys = resolve_chat_deep_prompt(conn)
    brief_defaults = chat_brief_dashboard_defaults_block(conn)
    anchor = build_email_anchor_block(conn)
    full_system = augment_system_prompt_with_time(
        f"{chat_sys.strip()}\n\n{CHAT_TOOL_INSTRUCTIONS_BLOCK}\n\n{CONTROLLER_PROTOCOL_BLOCK}\n\n{brief_defaults}\n\n{anchor}"
    )
    api_msgs: list[dict[str, Any]] = [{"role": "system", "content": full_system}]
    for m in messages:
        role, content = m.get("role"), m.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        c = content.strip()
        if not c:
            continue
        if len(c) > 48000:
            c = c[:48000] + "\n…[已截断]"
        api_msgs.append({"role": role, "content": c})

    if len(api_msgs) < 2:
        return {"ok": False, "error": "至少需要一条非空的用户或助手消息"}

    # 服务端兜底：模仿“已读/未读”那种可执行路径，降低模型遗漏工具调用导致的失败概率。
    last_user = ""
    for m in reversed(api_msgs):
        if m.get("role") == "user":
            last_user = (m.get("content") or "").strip()
            break
    if last_user and bool(getattr(cfg, "ai_router_v2_enabled", True)):
        cal_reply = _handle_calendar_fast_path(conn, messages, last_user, scope=scope)
        if cal_reply:
            return {"ok": True, "reply": cal_reply}
        if _is_mail_info_query(last_user):
            db_reply = _db_answer_mail_info(conn, last_user)
            if db_reply:
                return {"ok": True, "reply": db_reply}
    client = make_client(conf["api_key"], conf["base_url"])
    model = conf["model"]
    use_tools = True
    max_rounds = 8

    try:
        for _ in range(max_rounds):
            kwargs: dict[str, Any] = {"model": model, "messages": api_msgs}
            if use_tools:
                kwargs["tools"] = CHAT_TOOLS
                kwargs["tool_choice"] = "auto"
            resp = client.chat.completions.create(**kwargs)
            msg = resp.choices[0].message
            tool_calls = getattr(msg, "tool_calls", None)

            if tool_calls:
                api_msgs.append(_assistant_message_to_api_dict(msg))
                saw_fetch = False
                fetch_ok = False
                for tc in tool_calls:
                    name = tc.function.name
                    out = _run_chat_tool(conn, cfg, name, tc.function.arguments or "{}")
                    if name in ("create_calendar_proposal", "prepare_calendar_changes"):
                        try:
                            payload = json.loads(out or "{}")
                        except json.JSONDecodeError:
                            payload = {}
                        pids: list[int] = []
                        if name == "create_calendar_proposal":
                            pid = payload.get("proposal_id")
                            if pid is not None:
                                try:
                                    pids = [int(pid)]
                                except (TypeError, ValueError):
                                    pids = []
                        else:
                            pids = [int(x) for x in (payload.get("proposal_ids") or []) if x is not None]
                        if pids:
                            bind_proposals_for_confirmation(
                                conn,
                                scope=scope,
                                proposal_ids=pids,
                                title="tool_created_pending",
                                ttl_minutes=30,
                            )
                    if name == CHAT_TOOL_FETCH_EMAIL:
                        saw_fetch = True
                        try:
                            payload = json.loads(out)
                            if payload.get("ok") and (payload.get("body_text") or "").strip():
                                fetch_ok = True
                        except json.JSONDecodeError:
                            pass
                    api_msgs.append({"role": "tool", "tool_call_id": tc.id, "content": out})
                if saw_fetch and fetch_ok:
                    deep_block = (
                        f"{deep_sys}\n\n"
                        "【说明】上一条或数条 role=tool 的消息中 JSON 的 body_text 即该邮件全文。"
                        "请严格基于全文与用户此前在对话中的问题作答，按上文「输出格式要求」组织答案（若适用）。"
                    )
                    api_msgs[0] = {"role": "system", "content": augment_system_prompt_with_time(deep_block)}
                    use_tools = False
                continue

            content_raw = msg.content or ""
            dsml_invokes = _parse_dsml_invokes(content_raw)
            if dsml_invokes:
                clean_assist = _strip_dsml_blocks(content_raw).strip()
                synthetic: list[dict[str, Any]] = []
                for i, (fname, params) in enumerate(dsml_invokes):
                    tcid = f"call_dsml_{i}"
                    synthetic.append(
                        {
                            "id": tcid,
                            "type": "function",
                            "function": {
                                "name": fname,
                                "arguments": json.dumps(params, ensure_ascii=False),
                            },
                        }
                    )
                api_msgs.append(
                    {
                        "role": "assistant",
                        "content": clean_assist or None,
                        "tool_calls": synthetic,
                    }
                )
                saw_fetch = False
                fetch_ok = False
                for tc in synthetic:
                    name = tc["function"]["name"]
                    out = _run_chat_tool(conn, cfg, name, tc["function"]["arguments"])
                    if name in ("create_calendar_proposal", "prepare_calendar_changes"):
                        try:
                            payload = json.loads(out or "{}")
                        except json.JSONDecodeError:
                            payload = {}
                        pids: list[int] = []
                        if name == "create_calendar_proposal":
                            pid = payload.get("proposal_id")
                            if pid is not None:
                                try:
                                    pids = [int(pid)]
                                except (TypeError, ValueError):
                                    pids = []
                        else:
                            pids = [int(x) for x in (payload.get("proposal_ids") or []) if x is not None]
                        if pids:
                            bind_proposals_for_confirmation(
                                conn,
                                scope=scope,
                                proposal_ids=pids,
                                title="synthetic_tool_created_pending",
                                ttl_minutes=30,
                            )
                    if name == CHAT_TOOL_FETCH_EMAIL:
                        saw_fetch = True
                        try:
                            payload = json.loads(out)
                            if payload.get("ok") and (payload.get("body_text") or "").strip():
                                fetch_ok = True
                        except json.JSONDecodeError:
                            pass
                    api_msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": out})
                if saw_fetch and fetch_ok:
                    deep_block = (
                        f"{deep_sys}\n\n"
                        "【说明】上一条或数条 role=tool 的消息中 JSON 的 body_text 即该邮件全文。"
                        "请严格基于全文与用户此前在对话中的问题作答，按上文「输出格式要求」组织答案（若适用）。"
                    )
                    api_msgs[0] = {"role": "system", "content": augment_system_prompt_with_time(deep_block)}
                    use_tools = False
                continue

            text = _strip_dsml_blocks((msg.content or "").strip()).strip()
            if text:
                return {"ok": True, "reply": text}
            return {"ok": False, "error": "模型返回空内容"}

        return {"ok": False, "error": "工具调用轮次过多，请简化问题后重试"}
    except Exception as e:
        return {"ok": False, "error": str(e)}
