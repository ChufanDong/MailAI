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
from app.fetch import load_imap_unseen_for_brief
from app.imap_sync import apply_emails_read_state_bulk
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

工具返回为 role=tool 的 JSON。若有 brief 字段，请用自然语言向用户总结要点，勿整段堆砌 JSON/XML。

禁止在回复正文里手写 <｜DSML｜、<|DSML| 或 XML 形式的伪工具调用；必须通过接口的 tools 调用上述函数。"""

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
    raw_lim = (kv_get(conn, KV_KEY_CHAT_DEFAULT_BRIEF_LIMIT) or "").strip()
    try:
        lim = int(raw_lim)
    except ValueError:
        lim = DEFAULT_CHAT_BRIEF_TOOL_LIMIT
    lim = max(1, min(30, lim))
    raw_mf = (kv_get(conn, KV_KEY_CHAT_DEFAULT_MAIL_FILTER) or "").strip().lower()
    if raw_mf not in ("all", "unread", "read"):
        raw_mf = DEFAULT_CHAT_BRIEF_TOOL_MAIL_FILTER
    return lim, raw_mf


def resolve_chat_tool_generate_brief_params(conn: Any, args: dict[str, Any]) -> tuple[int, int, str]:
    """
    解析对话工具 generate_email_brief 的参数。
    对省略或 JSON null 的 limit / mail_filter 使用 Dashboard 默认，避免误用硬编码 all+10 导致
    「用户要未读、模型却未传 mail_filter」时仍按「全部最近 N 封」取信。
    """
    def_lim, def_mf = resolve_chat_brief_tool_defaults(conn)
    raw_lim = args.get("limit")
    if raw_lim is None:
        limit = def_lim
    else:
        try:
            limit = int(raw_lim)
        except (TypeError, ValueError):
            limit = def_lim
    limit = max(1, min(30, limit))

    raw_mf = args.get("mail_filter")
    if raw_mf is None:
        mail_filter = def_mf
    else:
        s = str(raw_mf).strip().lower()
        if not s:
            mail_filter = def_mf
        elif s in ("all", "unread", "read"):
            mail_filter = s
        else:
            mail_filter = def_mf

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


def resolve_chat_tool_imap_unread_params(conn: Any, args: dict[str, Any]) -> tuple[int, int]:
    """省略的 max_emails 使用 Dashboard 的默认 limit（与本地简报默认封数一致）。"""
    def_lim, _ = resolve_chat_brief_tool_defaults(conn)
    raw_me = args.get("max_emails")
    if raw_me is None:
        max_em = def_lim
    else:
        try:
            max_em = int(raw_me)
        except (TypeError, ValueError):
            max_em = def_lim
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
    raw = (kv_get(conn, KV_KEY_BRIEF_PROMPT) or "").strip()
    return raw if raw else DEFAULT_BRIEF_SYSTEM_PROMPT


def get_brief_panel_state(conn: Any) -> dict[str, Any]:
    return {
        "brief_system_prompt": resolve_brief_system_prompt(conn),
        "last_brief": kv_get(conn, KV_KEY_BRIEF_LAST) or "",
        "last_brief_at": kv_get(conn, KV_KEY_BRIEF_AT) or "",
        "last_brief_count": kv_get(conn, KV_KEY_BRIEF_COUNT) or "",
    }


def _build_brief_user_blob(rows: list[dict[str, Any]], max_body_each: int) -> str:
    parts: list[str] = []
    for i, r in enumerate(rows, 1):
        subj = r.get("subject") or ""
        frm = r.get("from_display") or r.get("from_addr") or ""
        to_ = r.get("to_addrs") or ""
        dt = r.get("date_iso") or r.get("fetched_at") or ""
        imap_seen = r.get("imap_seen")
        if imap_seen is None:
            seen_line = "- 本地状态: （未知）\n"
        else:
            seen_line = "- 本地状态: " + ("已读" if int(imap_seen) else "未读") + "\n"
        body = (r.get("body_text") or "").strip()
        if len(body) > max_body_each:
            body = body[:max_body_each] + "\n…[正文已截断]"
        asum = (r.get("ai_summary") or "").strip()
        asum_line = f"\n单封 AI 摘要(JSON):\n{asum[:1200]}" + ("…" if len(asum) > 1200 else "") if asum else ""
        parts.append(
            f"### 邮件 {i} · [ID: {r.get('id')}]\n"
            f"- 主题: {subj}\n"
            f"- 发件人: {frm}\n"
            f"- 收件人: {to_}\n"
            f"- 时间: {dt}\n"
            f"{seen_line}"
            f"{asum_line}"
            f"- 正文摘录:\n{body or '（无正文）'}"
        )
    return "\n\n---\n\n".join(parts)


def _run_brief_llm_and_save(
    conn: Any,
    cfg: Settings,
    rows: list[dict[str, Any]],
    *,
    max_body_each: int,
    mode: str = "recent_db",
    mail_filter: str | None = None,
) -> dict[str, Any]:
    if not rows:
        return {"ok": False, "error": "没有可用于简报的邮件", "mode": mode}
    conf = resolve_ai_config(conn, cfg)
    if not conf["api_key"]:
        return {"ok": False, "error": "未配置 AI_API_KEY（请在 .env 中设置）", "mode": mode}

    mbe = max(200, min(16000, int(max_body_each)))
    user_blob = _build_brief_user_blob(rows, max_body_each=mbe)
    system_prompt = augment_system_prompt_with_time(resolve_brief_system_prompt(conn))
    client = make_client(conf["api_key"], conf["base_url"])
    try:
        resp = client.chat.completions.create(
            model=conf["model"],
            messages=[
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": f"以下共 {len(rows)} 封邮件，请生成一份合并简报：\n\n{user_blob}",
                },
            ],
        )
        text = (resp.choices[0].message.content or "").strip()
    except Exception as e:
        return {"ok": False, "error": str(e), "mode": mode}

    now = datetime.now(SYDNEY_TZ).strftime("%Y-%m-%d %H:%M Australia/Sydney")
    kv_set(conn, KV_KEY_BRIEF_LAST, text)
    kv_set(conn, KV_KEY_BRIEF_AT, now)
    kv_set(conn, KV_KEY_BRIEF_COUNT, str(len(rows)))
    conn.commit()
    custom_brief_sys = bool((kv_get(conn, KV_KEY_BRIEF_PROMPT) or "").strip())
    email_ids = [int(r["id"]) for r in rows if r.get("id") is not None]
    out: dict[str, Any] = {
        "ok": True,
        "brief": text,
        "used_count": len(rows),
        "email_ids": email_ids,
        "last_brief_at": now,
        "mode": mode,
        # 与面板「简报 System Prompt」一致：有保存则用 KV，否则用内置 DEFAULT_BRIEF_SYSTEM_PROMPT
        "brief_system_prompt_source": "dashboard_kv" if custom_brief_sys else "default_builtin",
    }
    if mail_filter is not None:
        out["mail_filter"] = mail_filter
    return out


def run_email_brief(
    conn: Any,
    cfg: Settings | None = None,
    *,
    limit: int = 10,
    max_body_each: int = 3500,
    mail_filter: str = "all",
) -> dict[str, Any]:
    """
    本地库合并简报。mail_filter: all=最近入库 N 封；unread=仅未读后取 N 封；read=仅已读后取 N 封。
    顺序均为 fetched_at DESC。
    """
    cfg = cfg or settings
    lim = max(1, min(30, int(limit)))
    mf = (mail_filter or "all").strip().lower()
    if mf not in ("all", "unread", "read"):
        mf = "all"
    if mf == "unread":
        where = "WHERE COALESCE(imap_seen, 0) = 0"
    elif mf == "read":
        where = "WHERE COALESCE(imap_seen, 0) != 0"
    else:
        where = ""
    cur = conn.execute(
        f"""
        SELECT id, subject, from_addr, from_display, to_addrs, date_iso, fetched_at,
               body_text, ai_summary, imap_seen
        FROM emails
        {where}
        ORDER BY fetched_at DESC
        LIMIT ?
        """,
        (lim,),
    )
    rows = [dict(r) for r in cur.fetchall()]
    if not rows:
        if mf == "unread":
            err = "本地库中没有未读邮件（无 imap_seen=0 的记录）。"
            ah = (
                "请明确告知用户：当前本地库没有未读邮件，无法生成未读简报；不要编造邮件或简报。"
                "可提示用户先「抓取未读」、或确认邮件是否已全部标为已读。"
            )
        elif mf == "read":
            err = "本地库中没有已读邮件（无 imap_seen≠0 的记录）。"
            ah = "请明确告知用户：当前没有已读邮件可供该筛选条件下的简报，不要编造内容。"
        else:
            err = "数据库中暂无邮件。"
            ah = "请明确告知用户：本地库尚无邮件，可先配置 IMAP 并抓取；不要编造简报。"
        return {
            "ok": False,
            "error": err,
            "mode": "recent_db",
            "mail_filter": mf,
            "assistant_hint": ah,
        }
    return _run_brief_llm_and_save(
        conn,
        cfg,
        rows,
        max_body_each=max_body_each,
        mode="recent_db",
        mail_filter=mf,
    )


def run_email_brief_from_imap_unread(
    conn: Any,
    cfg: Settings | None = None,
    *,
    max_emails: int = 30,
    max_body_each: int = 3500,
) -> dict[str, Any]:
    cfg = cfg or settings
    meta = load_imap_unseen_for_brief(conn, max_emails=max_emails)
    if not meta.get("ok"):
        return {
            "ok": False,
            "error": meta.get("error", "IMAP 未读拉取失败"),
            "detail": meta.get("detail"),
            "mode": "imap_unread",
            "assistant_hint": (
                "请如实说明无法从邮箱拉取未读（未配置 IMAP、网络或登录失败等），不要编造简报。"
                "可建议用户检查 .env 中的 IMAP 配置。"
            ),
        }
    rows = meta.get("rows") or []
    if not rows:
        return {
            "ok": False,
            "error": meta.get("message") or "当前 IMAP 文件夹中没有未读邮件",
            "mode": "imap_unread",
            "unread_count": 0,
            "assistant_hint": (
                "请明确告知用户：当前邮箱（配置的 IMAP 文件夹）里没有未读邮件，或未能成功入库；"
                "不要编造邮件或简报。可说明这与「本地库未读」可能不一致，若需可改用本地未读简报。"
            ),
        }
    return _run_brief_llm_and_save(
        conn,
        cfg,
        rows,
        max_body_each=max_body_each,
        mode="imap_unread",
    )


CHAT_TOOL_FETCH_EMAIL = "fetch_email_fulltext"
CHAT_TOOL_GENERATE_BRIEF = "generate_email_brief"
CHAT_TOOL_BRIEF_IMAP_UNREAD = "generate_email_brief_imap_unread"
CHAT_TOOL_SET_EMAILS_READ_STATE = "set_emails_read_state"

CHAT_TOOLS: list[dict[str, Any]] = [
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
]


def _tool_set_emails_read_state(conn: Any, args: dict[str, Any]) -> str:
    ids_raw = args.get("ids")
    if not isinstance(ids_raw, list) or len(ids_raw) == 0:
        return json.dumps({"ok": False, "error": "ids 须为非空整数数组"}, ensure_ascii=False)
    parsed: list[int] = []
    for x in ids_raw[:200]:
        try:
            parsed.append(int(x))
        except (TypeError, ValueError):
            continue
    if not parsed:
        return json.dumps({"ok": False, "error": "ids 中无有效整数"}, ensure_ascii=False)
    ids_u = list(dict.fromkeys(parsed))
    rarg = args.get("read")
    if rarg is None:
        return json.dumps(
            {"ok": False, "error": "缺少 read：true 为已读，false 为未读"},
            ensure_ascii=False,
        )
    if isinstance(rarg, bool):
        read = rarg
    elif isinstance(rarg, str):
        s = rarg.strip().lower()
        read = s in ("1", "true", "yes", "已读")
    else:
        read = bool(rarg)
    out = apply_emails_read_state_bulk(conn, ids_u, read)
    return json.dumps(
        {
            "ok": out.get("ok", True),
            "read": read,
            "updated": out.get("updated", 0),
            "errors": out.get("errors", []),
            "imap": out.get("imap"),
            "hint": "仅在用户明确要求时调用本工具；本地与邮箱状态已按 read 参数更新（未配置 IMAP 时可能仅本地）。",
        },
        ensure_ascii=False,
    )


def _build_email_anchor_block(conn: Any, *, limit: int = 60) -> str:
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


def _tool_fetch_email_fulltext(conn: Any, email_id: int) -> str:
    row = get_email_by_id(conn, int(email_id))
    if row is None:
        return json.dumps({"ok": False, "error": "邮件不存在", "email_id": email_id}, ensure_ascii=False)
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


def _brief_result_to_tool_json(result: dict[str, Any]) -> str:
    if not result.get("ok"):
        out = dict(result)
        if not out.get("assistant_hint"):
            out["assistant_hint"] = (
                "简报未生成。请根据 error 向用户如实说明原因，不要编造邮件内容或简报正文。"
            )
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


def _run_chat_tool(conn: Any, cfg: Settings, name: str, arguments_json: str) -> str:
    try:
        args = json.loads(arguments_json or "{}")
    except json.JSONDecodeError:
        return json.dumps({"ok": False, "error": "工具参数不是合法 JSON"}, ensure_ascii=False)
    if name == CHAT_TOOL_FETCH_EMAIL:
        eid = args.get("email_id")
        if eid is None:
            return json.dumps({"ok": False, "error": "缺少 email_id"}, ensure_ascii=False)
        try:
            return _tool_fetch_email_fulltext(conn, int(eid))
        except (TypeError, ValueError):
            return json.dumps({"ok": False, "error": "email_id 须为整数"}, ensure_ascii=False)
    if name == CHAT_TOOL_GENERATE_BRIEF:
        limit, mbe, mail_filter = resolve_chat_tool_generate_brief_params(conn, args)
        r = run_email_brief(
            conn, cfg, limit=limit, max_body_each=mbe, mail_filter=mail_filter
        )
        return _brief_result_to_tool_json(r)
    if name == CHAT_TOOL_BRIEF_IMAP_UNREAD:
        max_em, mbe = resolve_chat_tool_imap_unread_params(conn, args)
        r = run_email_brief_from_imap_unread(conn, cfg, max_emails=max_em, max_body_each=mbe)
        return _brief_result_to_tool_json(r)
    if name == CHAT_TOOL_SET_EMAILS_READ_STATE:
        return _tool_set_emails_read_state(conn, args)
    return json.dumps({"ok": False, "error": f"未知工具: {name}"}, ensure_ascii=False)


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


def run_chat_completion(
    conn: Any,
    cfg: Settings | None,
    messages: list[dict[str, str]],
) -> dict[str, Any]:
    cfg = cfg or settings
    conf = resolve_ai_config(conn, cfg)
    if not conf["api_key"]:
        return {"ok": False, "error": "未配置 AI_API_KEY（请在 .env 中设置）"}

    chat_sys = resolve_chat_system_prompt(conn)
    deep_sys = resolve_chat_deep_prompt(conn)
    brief_defaults = chat_brief_dashboard_defaults_block(conn)
    anchor = _build_email_anchor_block(conn)
    full_system = augment_system_prompt_with_time(
        f"{chat_sys.strip()}\n\n{CHAT_TOOL_INSTRUCTIONS_BLOCK}\n\n{brief_defaults}\n\n{anchor}"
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
