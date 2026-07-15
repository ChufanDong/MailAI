import { $ } from './utils.js';

export function createAIConfigModule({ fetchJson, setStatus, loadList }) {
  function chatBriefDefaultsPayload() {
    const lim = Math.min(30, Math.max(1, parseInt(($('chat-default-brief-limit')?.value || '10'), 10) || 10));
    const mf = ($('chat-default-mail-filter')?.value || 'all');
    return { chat_default_brief_limit: lim, chat_default_mail_filter: mf };
  }

  async function loadAiSettings() {
    const out = await fetchJson('/api/ai/settings');
    if (out.notJson || !out.ok || !out.data) {
      if ($('ai-key-hint')) $('ai-key-hint').textContent = '无法加载 AI 设置';
      return;
    }
    const d = out.data;
    const setInput = (id, val) => {
      const el = $(id);
      if (el) el.value = val || '';
    };
    setInput('ai-prompt', d.system_prompt);
    setInput('ai-model', d.model);
    setInput('ai-base-url', d.base_url);
    setInput('brief-prompt', d.brief_system_prompt);
    setInput('chat-system-prompt', d.chat_system_prompt);
    setInput('chat-deep-prompt', d.chat_deep_prompt);
    if ($('chat-default-mail-filter') && d.chat_default_mail_filter) $('chat-default-mail-filter').value = d.chat_default_mail_filter;
    if ($('chat-default-brief-limit') && d.chat_default_brief_limit != null) $('chat-default-brief-limit').value = String(d.chat_default_brief_limit);
    if ($('brief-output')) $('brief-output').textContent = d.last_brief || '（尚无简报，点击「一键生成简报」）';
    if ($('brief-meta')) $('brief-meta').textContent = d.last_brief_at ? ('上次生成: ' + d.last_brief_at + ' · 共 ' + (d.last_brief_count || 0) + ' 封') : '';
    if ($('ai-key-hint')) $('ai-key-hint').textContent = d.api_key_configured ? '已配置 AI_API_KEY（.env）' : '未检测到 AI_API_KEY';
  }

  async function saveAISettings() {
    setStatus('正在保存 AI 设置…');
    const out = await fetchJson('/api/ai/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        system_prompt: $('ai-prompt')?.value || '',
        brief_system_prompt: $('brief-prompt')?.value || '',
        chat_system_prompt: $('chat-system-prompt')?.value || '',
        chat_deep_prompt: $('chat-deep-prompt')?.value || '',
        model: $('ai-model')?.value || '',
        base_url: $('ai-base-url')?.value || '',
        ...chatBriefDefaultsPayload(),
      }),
    });
    setStatus(out.data || out);
    await loadAiSettings();
  }

  async function runBatchSummary() {
    setStatus('AI 批量摘要执行中…');
    const lim = Math.min(50, Math.max(1, parseInt(($('ai-run-limit')?.value || '10'), 10) || 10));
    const out = await fetchJson('/api/ai/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ limit: lim }),
    });
    setStatus({ ai_batch: out.data || out });
    await loadList();
  }

  async function runBrief() {
    setStatus('正在生成简报…');
    const lim = Math.min(30, Math.max(1, parseInt(($('brief-limit')?.value || '10'), 10) || 10));
    const maxB = Math.min(16000, Math.max(500, parseInt(($('brief-max-body')?.value || '3500'), 10) || 3500));
    const briefFilter = $('brief-mail-filter')?.value || 'unread';
    if ($('brief-output')) $('brief-output').textContent = '生成中，请稍候…';
    const out = await fetchJson('/api/ai/brief', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ limit: lim, max_body_each: maxB, mail_filter: briefFilter }),
    });
    if (!out.ok || !out.data?.ok) {
      if ($('brief-output')) $('brief-output').textContent = out?.data?.error || '生成失败';
      setStatus({ brief_failed: true, detail: out.data || out });
      return;
    }
    if ($('brief-output')) $('brief-output').textContent = out.data.brief || '';
    if ($('brief-meta')) $('brief-meta').textContent = '本次: ' + (out.data.last_brief_at || '') + ' · 合并 ' + (out.data.used_count || 0) + ' 封';
    setStatus({ brief_ok: true, used_count: out.data.used_count });
  }

  async function saveChatPromptOnly() {
    setStatus('正在保存对话策略…');
    const out = await fetchJson('/api/ai/settings', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        chat_system_prompt: $('chat-system-prompt')?.value || '',
        chat_deep_prompt: $('chat-deep-prompt')?.value || '',
        ...chatBriefDefaultsPayload(),
      }),
    });
    setStatus(out.data || out);
  }

  function bindEvents() {
    $('btn-ai-save')?.addEventListener('click', saveAISettings);
    $('btn-chat-prompt-save')?.addEventListener('click', saveChatPromptOnly);
    $('btn-ai-run')?.addEventListener('click', runBatchSummary);
    $('btn-brief-run')?.addEventListener('click', runBrief);
    $('btn-brief-save')?.addEventListener('click', saveAISettings);
  }

  return { bindEvents, loadAiSettings };
}
