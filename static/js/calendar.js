import { createChatModule } from "./chat.js";

const $ = (id) => document.getElementById(id);
const state = {
  selectedDate: new Date().toISOString().slice(0, 10),
  eventsByDate: new Map(),
};

function setStatus(v) {
  const el = $("status");
  if (!el) return;
  el.textContent = typeof v === "string" ? v : JSON.stringify(v, null, 2);
}

async function fetchJson(url, options) {
  const r = await fetch(url, options);
  const text = await r.text();
  try {
    const data = text ? JSON.parse(text) : null;
    return { ok: r.ok, status: r.status, data };
  } catch (_e) {
    return { ok: false, status: r.status, notJson: true, textPreview: text.slice(0, 500) };
  }
}

function toDateKey(dateObj) {
  const y = dateObj.getFullYear();
  const m = String(dateObj.getMonth() + 1).padStart(2, "0");
  const d = String(dateObj.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function parseDateKey(dateKey) {
  const [y, m, d] = String(dateKey).split("-").map((x) => Number(x));
  return new Date(y, (m || 1) - 1, d || 1);
}

function shiftDays(dateObj, delta) {
  const d = new Date(dateObj);
  d.setDate(d.getDate() + delta);
  return d;
}

function weekStartSunday(dateObj) {
  const d = new Date(dateObj);
  const dow = d.getDay(); // 0=Sun
  return shiftDays(d, -dow);
}

function renderWeekHeader() {
  const el = $("week-header");
  if (!el) return;
  const labels = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
  el.innerHTML = labels.map((x) => `<div class="head-cell">${x}</div>`).join("");
}

async function loadDayEvents(dateKey) {
  setStatus({ loading: true, message: "正在加载该日日程…" });
  state.selectedDate = dateKey;
  $("date-input").value = dateKey;
  const out = await fetchJson("/api/calendar/events?date=" + encodeURIComponent(dateKey));
  if (!out.ok || !out.data?.ok) {
    setStatus(out.data || out);
    return;
  }
  const items = out.data.items || [];
  // 优先使用全量缓存中的该日数据，避免与全量计数不同步
  const cached = state.eventsByDate.get(dateKey);
  renderDayEvents(Array.isArray(cached) ? cached : items);
  setStatus({ loaded: items.length, date: dateKey });
  renderMonthGrid();
}

function renderDayEvents(items) {
  const box = $("day-events");
  if (!box) return;
  if (!items.length) {
    box.innerHTML = '<div class="item">当天暂无日程</div>';
    return;
  }
  box.innerHTML = items
    .map((x) => {
      const tm = (x.start_iso || "").replace("T", " ").slice(0, 16);
      return `<div class="item"><div class="item-title">${escapeHtml(x.title || "未命名日程")}</div><div class="item-meta">${escapeHtml(tm)} · ${escapeHtml(x.timezone || "local")}</div><div class="controls" style="margin-top:0.35rem"><button class="btn" data-del-event-id="${x.id}" type="button">删除</button></div></div>`;
    })
    .join("");
  bindDeleteButtons(box);
}

async function loadAllEvents() {
  setStatus({ loading: true, message: "正在读取全部已导入日程…" });
  const out = await fetchJson("/api/calendar/events");
  const box = $("all-events");
  if (!box) return;
  if (!out.ok || !out.data?.ok) {
    box.innerHTML = '<div class="item">读取全部日程失败</div>';
    return;
  }
  const items = out.data.items || [];
  state.eventsByDate = new Map();
  if (!items.length) {
    box.innerHTML = '<div class="item">暂无已导入日程</div>';
    renderMonthGrid();
    renderDayEvents([]);
    return;
  }
  for (const e of items) {
    if (!state.eventsByDate.has(e.date_key)) state.eventsByDate.set(e.date_key, []);
    state.eventsByDate.get(e.date_key).push(e);
  }
  box.innerHTML = items
    .slice(0, 150)
    .map((x) => {
      const tm = (x.start_iso || "").replace("T", " ").slice(0, 16);
      return `<div class="item"><div class="item-title">${escapeHtml(x.title || "未命名日程")}</div><div class="item-meta">${escapeHtml(x.date_key || "")} · ${escapeHtml(tm)} · ${escapeHtml(x.timezone || "local")}</div><div class="controls" style="margin-top:0.35rem"><button class="btn" data-del-event-id="${x.id}" type="button">删除</button></div></div>`;
    })
    .join("");
  bindDeleteButtons(box);
  renderMonthGrid();
  renderDayEvents(state.eventsByDate.get(state.selectedDate) || []);
}

function bindDeleteButtons(scopeEl) {
  scopeEl.querySelectorAll("[data-del-event-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-del-event-id");
      const yes = window.confirm("确认删除这条日程吗？");
      if (!yes) return;
      setStatus({ loading: true, message: "正在删除日程…" });
      const out = await fetchJson("/api/calendar/events/" + encodeURIComponent(id), {
        method: "DELETE",
      });
      setStatus(out.data || out);
      await loadAllEvents();
      await loadDayEvents(state.selectedDate);
    });
  });
}

function renderMonthGrid() {
  const root = $("month-grid");
  if (!root) return;
  const d = parseDateKey(state.selectedDate);
  const focusMonth = d.getMonth();
  // 要求：本周放在第二行（不含星期标题），所以网格从“本周起点往前一周”开始
  const start = shiftDays(weekStartSunday(d), -7);
  const chunks = [];
  for (let i = 0; i < 42; i += 1) {
    const day = shiftDays(start, i);
    const key = toDateKey(day);
    const events = state.eventsByDate.get(key) || [];
    const active = key === state.selectedDate ? " active" : "";
    const muted = day.getMonth() !== focusMonth ? " muted" : "";
    const label = `${day.getMonth() + 1}/${day.getDate()}`;
    const summary = summarizeDayEvents(events);
    chunks.push(`<div class="cell${active}${muted}" data-date="${key}"><div class="cell-day">${label}</div><div class="cell-count">${summary}</div></div>`);
  }
  root.innerHTML = chunks.join("");
  root.querySelectorAll(".cell").forEach((el) => {
    el.addEventListener("click", () => {
      const key = el.getAttribute("data-date");
      loadDayEvents(key);
    });
  });
}

function eventWeight(e) {
  const t = String(e?.title || "").toLowerCase();
  if (t.includes("考试") || t.includes("exam")) return 100;
  if (t.includes("作业") || t.includes("assignment") || t.includes("deadline")) return 80;
  if (t.includes("测验") || t.includes("quiz")) return 65;
  return 40;
}

function classifyEventType(title) {
  const t = String(title || "").toLowerCase();
  if (t.includes("考试") || t.includes("exam")) return "考试";
  if (t.includes("作业") || t.includes("assignment") || t.includes("deadline")) return "作业";
  if (t.includes("测验") || t.includes("quiz")) return "测验";
  if (t.includes("实验") || t.includes("lab")) return "实验";
  if (t.includes("lecture") || t.includes("讲座") || t.includes("课堂")) return "课程";
  return "事项";
}

function summarizeDayEvents(events) {
  if (!events || !events.length) return "";
  const counts = new Map();
  for (const e of events) {
    const typ = classifyEventType(e.title);
    counts.set(typ, (counts.get(typ) || 0) + 1);
  }
  const countParts = [...counts.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(([k, v]) => `${v}个${k}`);

  const sorted = [...events].sort((a, b) => eventWeight(b) - eventWeight(a));
  const top = sorted[0];
  const topTitle = String(top?.title || "").trim();
  const tail = events.length > 1 ? ` 等${events.length - 1}项待办` : "";

  // 两行：第一行类型统计；第二行最重要事项（不足则截断）
  const line1 = countParts.slice(0, 2).join(" ");
  const shortTop = topTitle.length > 12 ? topTitle.slice(0, 12) + "…" : topTitle;
  return `${line1}\n${shortTop}${tail}`;
}

function escapeHtml(s) {
  const m = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };
  return String(s ?? "").replace(/[&<>"']/g, (c) => m[c] || c);
}

async function loadSources() {
  setStatus({ loading: true, message: "正在读取日历来源…" });
  const out = await fetchJson("/api/calendar/sources");
  const box = $("source-list");
  if (!box) return;
  if (!out.ok || !out.data?.ok) {
    box.innerHTML = '<div class="item">读取来源失败</div>';
    return;
  }
  const items = out.data.items || [];
  if (!items.length) {
    box.innerHTML = '<div class="item">暂无日历来源</div>';
    return;
  }
  box.innerHTML = items.map((x) => {
    return `<div class="item"><div class="item-title">${escapeHtml(x.name)}</div><div class="item-meta">${escapeHtml(x.source_type)} · ${escapeHtml(x.last_sync_at || "未同步")}</div><div class="controls"><button class="btn" data-sync-id="${x.id}" type="button">同步</button></div></div>`;
  }).join("");
  box.querySelectorAll("[data-sync-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const sid = btn.getAttribute("data-sync-id");
      const s = await fetchJson("/api/calendar/sources/" + encodeURIComponent(sid) + "/sync", { method: "POST" });
      setStatus(s.data || s);
      await loadSources();
      await loadDayEvents(state.selectedDate);
      await loadAllEvents();
    });
  });
}

async function addSource() {
  setStatus({ loading: true, message: "正在添加日历来源…" });
  const payload = {
    name: $("source-name")?.value?.trim() || "",
    url: $("source-url")?.value?.trim() || "",
    source_type: $("source-type")?.value || "ics",
  };
  const out = await fetchJson("/api/calendar/sources", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  setStatus(out.data || out);
  if (out.ok && out.data?.ok) {
    $("source-name").value = "";
    $("source-url").value = "";
    await loadSources();
    await loadAllEvents();
  }
}

async function loadProposals() {
  setStatus({ loading: true, message: "正在读取待确认建议…" });
  const out = await fetchJson("/api/calendar/proposals?status=pending&limit=200");
  const box = $("proposal-list");
  if (!box) return;
  if (!out.ok || !out.data?.ok) {
    box.innerHTML = '<div class="item">读取建议失败</div>';
    return;
  }
  const items = out.data.items || [];
  if (!items.length) {
    box.innerHTML = '<div class="item">暂无待确认建议</div>';
    return;
  }
  box.innerHTML = items.map((x) => {
    return `<div class="item"><div class="item-title">${escapeHtml(x.title)}</div><div class="item-meta">${escapeHtml((x.start_iso || "").replace("T", " ").slice(0, 16))}</div><div class="controls"><button class="btn" data-approve-id="${x.id}" type="button">确认</button><button class="btn" data-reject-id="${x.id}" type="button">拒绝</button></div></div>`;
  }).join("");
  box.querySelectorAll("[data-approve-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-approve-id");
      const out2 = await fetchJson("/api/calendar/proposals/" + encodeURIComponent(id) + "/approve", { method: "POST" });
      setStatus(out2.data || out2);
      await loadProposals();
      await loadDayEvents(state.selectedDate);
    });
  });
  box.querySelectorAll("[data-reject-id]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.getAttribute("data-reject-id");
      const out2 = await fetchJson("/api/calendar/proposals/" + encodeURIComponent(id) + "/reject", { method: "POST" });
      setStatus(out2.data || out2);
      await loadProposals();
    });
  });
}

async function generateProposals() {
  setStatus({ loading: true, message: "正在根据动作生成日程建议…" });
  const out = await fetchJson("/api/calendar/proposals/from-actions", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ limit: 80 }),
  });
  setStatus(out.data || out);
  await loadProposals();
}

function bindEvents() {
  $("btn-day-load")?.addEventListener("click", () => {
    const date = $("date-input")?.value || state.selectedDate;
    loadDayEvents(date);
  });
  $("btn-source-add")?.addEventListener("click", addSource);
  $("btn-proposal-gen")?.addEventListener("click", generateProposals);
}

async function boot() {
  renderWeekHeader();
  const chatModule = createChatModule({
    fetchJson,
    setStatus,
    historyStorageKey: "rmfm_chat_history_shared_v1",
    promptStorageKey: "rmfm_prompt_calendar",
    promptInputId: null,
    promptLabel: "日程页专属 Prompt",
  });
  chatModule.bindEvents();
  bindEvents();
  const now = new Date();
  const dk = toDateKey(now);
  $("date-input").value = dk;
  await loadDayEvents(dk);
  await loadAllEvents();
  await loadSources();
  await loadProposals();
}

boot();
