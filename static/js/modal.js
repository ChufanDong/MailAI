import { $, fmtSydney, formatAiJson, kv, renderCleanedBody } from './utils.js';

export function createModalModule({ fetchJson }) {
  const modal = $('modal');
  const modalMetaBlock = $('modal-meta-block');
  const modalTitle = $('modal-title');
  const modalBody = $('modal-body');
  const modalAiBody = $('modal-ai-body');
  let modalCurrentId = null;

  function closeModal() {
    modal?.classList.remove('open');
    modalCurrentId = null;
  }

  async function openDetail(id) {
    modalCurrentId = id;
    if (!modal) return;
    modalBody.textContent = '加载中…';
    modal.classList.add('open');
    const out = await fetchJson('/api/emails/' + encodeURIComponent(id));
    if (out.notJson || !out.ok || !out.data) {
      modalBody.textContent = '加载失败';
      return;
    }
    const it = out.data;
    modalTitle.textContent = it.subject || '(无主题)';
    modalMetaBlock.innerHTML =
      kv('发件人', it.from_display || it.from_addr || '—') +
      kv('发件时间', fmtSydney(it.date_iso || it.fetched_at));
    modalBody.innerHTML = renderCleanedBody(it.body_text || '(无正文)');
    modalAiBody.innerHTML = it.ai_summary ? formatAiJson(it.ai_summary) : '<span class="ai-json-empty">暂无摘要</span>';
  }

  function getCurrentId() {
    return modalCurrentId;
  }

  return { closeModal, openDetail, getCurrentId };
}
