import { $ } from './utils.js';

export function createChatModule({
  fetchJson,
  setStatus,
  historyStorageKey = 'rmfm_chat_history_shared_v1',
  promptStorageKey = null,
  promptInputId = null,
  promptLabel = '页面 Prompt',
}) {
  let chatMessages = [];
  let chatSending = false;
  let typingTimer = null;
  let pendingAction = null;
  const promptInput = promptInputId ? $(promptInputId) : null;
  let storedPrompt = '';

  async function loadHistory() {
    const out = await fetchJson('/api/chat/history');
    if (out.ok && out.data?.ok && Array.isArray(out.data.items)) {
      chatMessages = out.data.items.slice(-100);
      return;
    }
    try {
      const raw = localStorage.getItem(historyStorageKey);
      if (!raw) return;
      const arr = JSON.parse(raw);
      if (Array.isArray(arr)) chatMessages = arr.filter((x) => x && (x.role === 'user' || x.role === 'assistant') && typeof x.content === 'string').slice(-100);
    } catch (_e) {
      chatMessages = [];
    }
  }

  async function saveHistory() {
    await fetchJson('/api/chat/history', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages: chatMessages.slice(-100) }),
    });
    try {
      localStorage.setItem(historyStorageKey, JSON.stringify(chatMessages.slice(-100)));
    } catch (_e) {
      // ignore storage quota failures
    }
  }

  function loadPrompt() {
    if (!promptStorageKey) return;
    const v = localStorage.getItem(promptStorageKey) || '';
    storedPrompt = v;
    if (promptInput) promptInput.value = v;
  }

  function savePrompt() {
    if (!promptStorageKey) return;
    const v = promptInput ? (promptInput.value || '') : storedPrompt;
    localStorage.setItem(promptStorageKey, v);
    storedPrompt = v;
    setStatus({ prompt_saved: true, prompt_label: promptLabel });
  }

  function withPagePrompt(messages) {
    const p = ((promptInput ? promptInput.value : storedPrompt) || '').trim();
    if (!p) return messages;
    return [{ role: 'user', content: `[${promptLabel}]\n${p}` }, ...messages];
  }

  function renderChatLog() {
    const log = $('chat-log');
    if (!log) return;
    log.innerHTML = '';
    const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c] || c));
    for (const m of chatMessages) {
      const wrap = document.createElement('div');
      wrap.className = 'chat-bubble ' + (m.role === 'user' ? 'chat-user' : 'chat-ai');
      wrap.innerHTML = '<div class="chat-role">' + (m.role === 'user' ? '你' : 'AI') + '</div><div class="chat-text">' + esc(m.content) + '</div>';
      log.appendChild(wrap);
    }
    log.scrollTop = log.scrollHeight;
    renderPendingActionBar();
  }

  function ensurePendingBar() {
    const log = $('chat-log');
    if (!log || !log.parentElement) return null;
    let bar = document.getElementById('chat-pending-action-bar');
    if (bar) return bar;
    bar = document.createElement('div');
    bar.id = 'chat-pending-action-bar';
    bar.style.marginTop = '0.45rem';
    bar.style.padding = '0.5rem 0.6rem';
    bar.style.border = '1px solid rgba(59,130,246,0.35)';
    bar.style.borderRadius = '8px';
    bar.style.background = 'rgba(59,130,246,0.08)';
    bar.style.display = 'none';
    const inputRow = log.parentElement.querySelector('.chat-input-row');
    if (inputRow) {
      log.parentElement.insertBefore(bar, inputRow);
    } else {
      log.parentElement.appendChild(bar);
    }
    return bar;
  }

  function renderPendingActionBar() {
    const bar = ensurePendingBar();
    if (!bar) return;
    if (!pendingAction || !Array.isArray(pendingAction.target_ids) || !pendingAction.target_ids.length) {
      bar.style.display = 'none';
      bar.innerHTML = '';
      return;
    }
    const count = pendingAction.target_ids.length;
    const ttlText = pendingAction.expires_at ? `（到期: ${String(pendingAction.expires_at).replace('T', ' ').slice(0, 16)}）` : '';
    bar.style.display = 'block';
    bar.innerHTML =
      `<div style="font-size:0.8rem;margin-bottom:0.4rem;">待确认操作：${count} 项 ${ttlText}</div>` +
      `<div style="display:flex;gap:0.5rem;flex-wrap:wrap;">` +
      `<button id="btn-pending-confirm" class="btn" type="button">确认执行</button>` +
      `<button id="btn-pending-cancel" class="btn" type="button">取消操作</button>` +
      `</div>`;
    document.getElementById('btn-pending-confirm')?.addEventListener('click', () => handlePendingAction(true));
    document.getElementById('btn-pending-cancel')?.addEventListener('click', () => handlePendingAction(false));
  }

  async function refreshPendingAction() {
    const out = await fetchJson('/api/chat/pending-action');
    pendingAction = out.ok && out.data?.ok ? out.data.pending || null : null;
    renderPendingActionBar();
  }

  async function handlePendingAction(confirm) {
    const out = await fetchJson('/api/chat/pending-action/confirm', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirm: Boolean(confirm) }),
    });
    const text = out?.data?.result?.message || out?.data?.error || (confirm ? '已确认执行。' : '已取消。');
    chatMessages.push({ role: 'assistant', content: text });
    await saveHistory();
    await refreshPendingAction();
    renderChatLog();
    setStatus(out.data || out);
  }

  async function sendChatMessage() {
    if (chatSending) return;
    const input = $('chat-input');
    const text = (input?.value || '').trim();
    if (!text) return;
    input.value = '';
    chatMessages.push({ role: 'user', content: text });
    await saveHistory();
    renderChatLog();
    chatSending = true;
    const sendBtn = $('btn-chat-send');
    if (sendBtn) sendBtn.disabled = true;
    const typingFrames = ['.··', '..·', '...'];
    chatMessages.push({ role: 'assistant', content: typingFrames[0] });
    renderChatLog();
    const pendingIdx = chatMessages.length - 1;
    setStatus('...');
    let dots = 1;
    typingTimer = setInterval(() => {
      dots = dots >= 3 ? 1 : dots + 1;
      if (chatMessages[pendingIdx]) {
        chatMessages[pendingIdx] = { role: 'assistant', content: typingFrames[dots - 1] };
        renderChatLog();
      }
    }, 350);
    // 不把“AI 正在输入…”占位消息发给后端模型，避免污染上下文
    const payloadMessages = withPagePrompt(chatMessages.slice(0, -1));
    const out = await fetchJson('/api/ai/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ messages: payloadMessages }),
    });
    if (typingTimer) {
      clearInterval(typingTimer);
      typingTimer = null;
    }
    const replyText =
      out?.data?.reply ||
      out?.data?.error ||
      out?.textPreview ||
      (out?.status ? `请求失败（HTTP ${out.status}）` : '') ||
      '我这边这轮没有拿到有效回复，请再发一次。';
    chatMessages[pendingIdx] = { role: 'assistant', content: replyText };
    await saveHistory();
    await refreshPendingAction();
    chatSending = false;
    if (sendBtn) sendBtn.disabled = false;
    renderChatLog();
    setStatus({ chat_round_ok: true });
  }

  function bindEvents() {
    loadHistory().then(async () => {
      renderChatLog();
      await refreshPendingAction();
    });
    loadPrompt();
    $('btn-chat-clear')?.addEventListener('click', () => {
      chatMessages = [];
      fetchJson('/api/chat/history', { method: 'DELETE' });
      saveHistory();
      renderChatLog();
      setStatus({ chat_cleared: true });
    });
    $('btn-chat-send')?.addEventListener('click', sendChatMessage);
    $('chat-input')?.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter' && !ev.shiftKey) {
        ev.preventDefault();
        sendChatMessage();
      }
    });
    if (promptInput) {
      promptInput.addEventListener('change', savePrompt);
      $('btn-chat-prompt-local-save')?.addEventListener('click', savePrompt);
    }
  }

  return { bindEvents };
}
