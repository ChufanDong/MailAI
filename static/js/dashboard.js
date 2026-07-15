import { createChatModule } from "./chat.js";
import { createAIConfigModule } from "./ai-config.js";

const $ = (id) => document.getElementById(id);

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

function captureConfigState() {
  const ids = [
    "ai-model",
    "ai-base-url",
    "ai-prompt",
    "brief-prompt",
    "brief-mail-filter",
    "brief-limit",
    "brief-max-body",
    "chat-system-prompt",
    "chat-default-mail-filter",
    "chat-default-brief-limit",
    "chat-deep-prompt",
    "prompt-mail",
    "prompt-calendar",
    "prompt-dashboard",
  ];
  const state = {};
  for (const id of ids) state[id] = $(id)?.value ?? "";
  return JSON.stringify(state);
}

function extractPromptFromHistory(labelCandidates) {
  try {
    const raw = localStorage.getItem("rmfm_chat_history_shared_v1");
    if (!raw) return "";
    const arr = JSON.parse(raw);
    if (!Array.isArray(arr)) return "";
    const labels = new Set(labelCandidates);
    for (let i = arr.length - 1; i >= 0; i -= 1) {
      const msg = arr[i];
      const c = typeof msg?.content === "string" ? msg.content : "";
      const m = c.match(/^\[(.+?)\]\n([\s\S]*)$/);
      if (!m) continue;
      const label = m[1]?.trim();
      if (labels.has(label)) return (m[2] || "").trim();
    }
  } catch (_e) {
    return "";
  }
  return "";
}

function boot() {
  const aiConfigModule = createAIConfigModule({
    fetchJson,
    setStatus,
    loadList: async () => {},
  });
  aiConfigModule.bindEvents();
  aiConfigModule.loadAiSettings();

  const chatModule = createChatModule({
    fetchJson,
    setStatus,
    historyStorageKey: "rmfm_chat_history_shared_v1",
    promptStorageKey: "rmfm_prompt_dashboard",
    promptInputId: null,
    promptLabel: "总览页专属 Prompt",
  });
  chatModule.bindEvents();

  const mail = $("prompt-mail");
  const cal = $("prompt-calendar");
  const dash = $("prompt-dashboard");
  const mailFromStorage = localStorage.getItem("rmfm_prompt_mail") || "";
  const calFromStorage = localStorage.getItem("rmfm_prompt_calendar") || "";
  const dashFromStorage = localStorage.getItem("rmfm_prompt_dashboard") || "";
  if (mail) {
    mail.value =
      mailFromStorage ||
      extractPromptFromHistory(["MailPage 专属 Prompt", "邮件页专属 Prompt"]);
  }
  if (cal) {
    cal.value =
      calFromStorage ||
      extractPromptFromHistory(["CalendarPage 专属 Prompt", "日程页专属 Prompt"]);
  }
  if (dash) {
    dash.value =
      dashFromStorage ||
      extractPromptFromHistory(["Dashboard 专属 Prompt", "总览页专属 Prompt"]);
  }
  $("btn-page-prompts-save")?.addEventListener("click", () => {
    localStorage.setItem("rmfm_prompt_mail", mail?.value || "");
    localStorage.setItem("rmfm_prompt_calendar", cal?.value || "");
    localStorage.setItem("rmfm_prompt_dashboard", dash?.value || "");
    setStatus({ page_prompts_saved: true });
    lastSavedSnapshot = captureConfigState();
  });

  const backdrop = $("ai-config-backdrop");
  const openBtn = $("btn-open-ai-config");
  const closeBtn = $("btn-close-ai-config");
  let lastSavedSnapshot = "";

  const setOpen = (open) => {
    if (!backdrop) return;
    backdrop.classList.toggle("open", open);
    backdrop.setAttribute("aria-hidden", open ? "false" : "true");
  };

  const maybeCloseWithSaveConfirm = () => {
    const current = captureConfigState();
    if (lastSavedSnapshot && current !== lastSavedSnapshot) {
      const shouldSave = window.confirm("检测到未保存修改，是否先保存？");
      if (shouldSave) {
        $("btn-ai-save")?.click();
        $("btn-page-prompts-save")?.click();
      }
    }
    setOpen(false);
  };

  openBtn?.addEventListener("click", () => {
    setOpen(true);
    if (!lastSavedSnapshot) lastSavedSnapshot = captureConfigState();
  });
  closeBtn?.addEventListener("click", maybeCloseWithSaveConfirm);
  backdrop?.addEventListener("click", (ev) => {
    if (ev.target === backdrop) maybeCloseWithSaveConfirm();
  });
  setTimeout(() => {
    lastSavedSnapshot = captureConfigState();
  }, 350);
}

boot();
