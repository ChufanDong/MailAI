import { $, escapeHtml, fmtSydney, kv, renderCleanedBody, setStatus } from './utils.js';

export function createInboxModule({ fetchJson, statusEl, openDetail }) {
  const listEl = $('list');
  let inboxListMode = 'unread';
  const selectedEmailIds = new Set();

  function getVisibleListEmailIds() {
    const ids = [];
    listEl.querySelectorAll('.email-select-cb').forEach((cb) => {
      const id = Number(cb.dataset.emailId);
      if (Number.isFinite(id)) ids.push(id);
    });
    return ids;
  }

  function syncMailSelectionUI() {
    const n = selectedEmailIds.size;
    const hint = $('mail-select-hint');
    const br = $('btn-mark-read');
    const bu = $('btn-mark-unread');
    const bsa = $('btn-select-all');
    const bsn = $('btn-select-none');
    const hasRows = listEl.querySelectorAll('.email-select-cb').length > 0;
    if (hint) hint.textContent = n ? ('已选 ' + n + ' 封') : '';
    if (br) br.disabled = n === 0;
    if (bu) bu.disabled = n === 0;
    if (bsa) bsa.disabled = !hasRows;
    if (bsn) bsn.disabled = n === 0;
  }

  function selectAllVisible() {
    const ids = getVisibleListEmailIds();
    ids.forEach((id) => selectedEmailIds.add(id));
    listEl.querySelectorAll('.email-select-cb').forEach((cb) => { cb.checked = true; });
    syncMailSelectionUI();
  }

  function clearMailSelection() {
    selectedEmailIds.clear();
    listEl.querySelectorAll('.email-select-cb').forEach((cb) => { cb.checked = false; });
    syncMailSelectionUI();
  }

  async function loadList() {
    listEl.innerHTML = '';
    selectedEmailIds.clear();
    syncMailSelectionUI();
    const q = inboxListMode === 'unread' ? '&unread_only=true' : '';
    const out = await fetchJson('/api/emails?limit=50' + q);
    if (out.notJson) {
      listEl.innerHTML = '<p class="hint">接口返回非 JSON。请重启服务。</p>';
      setStatus(statusEl, out);
      return;
    }
    if (!out.ok && out.data?.error) {
      listEl.innerHTML = '<p class="hint">' + escapeHtml(out.data.detail || out.data.error) + '</p>';
      setStatus(statusEl, out.data);
      return;
    }
    const items = (out.data || {}).items || [];
    if (!items.length) {
      listEl.innerHTML = '<p class="hint">' + (inboxListMode === 'unread' ? '暂无未读记录。' : '暂无记录。') + '</p>';
      return;
    }
    for (const it of items) {
      const unread = it.imap_seen === 0 || it.imap_seen === false;
      const unreadMark = unread ? '<span class="badge badge-unread">未读</span> ' : '';
      const d = document.createElement('div');
      d.className = 'card';
      d.dataset.id = String(it.id);
      d.innerHTML =
        '<div class="card-mail-inner">' +
        '<label class="card-cb" onclick="event.stopPropagation()"><input type="checkbox" class="email-select-cb" data-email-id="' + it.id + '" /></label>' +
        '<div class="card-mail-body" tabindex="0" role="button">' +
        '<div class="sub">' + unreadMark + escapeHtml(it.subject || '(无主题)') + '</div>' +
        '<div class="kv-list">' + kv('发件时间', fmtSydney(it.date_iso || it.fetched_at)) + kv('发件人', it.from_display || it.from_addr || '—') + '</div>' +
        '<div class="preview"><div class="preview-label">清洗后预览</div><div class="hint body-cleaned">' + renderCleanedBody(it.body_preview || '') + '</div></div>' +
        '</div></div>';
      const cb = d.querySelector('.email-select-cb');
      const bodyEl = d.querySelector('.card-mail-body');
      cb?.addEventListener('change', () => {
        const idNum = Number(it.id);
        if (cb.checked) selectedEmailIds.add(idNum); else selectedEmailIds.delete(idNum);
        syncMailSelectionUI();
      });
      bodyEl?.addEventListener('click', () => openDetail(it.id));
      bodyEl?.addEventListener('keydown', (ev) => {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          openDetail(it.id);
        }
      });
      listEl.appendChild(d);
    }
    syncMailSelectionUI();
  }

  async function applyReadStateToIds(ids, read) {
    if (!ids.length) return;
    setStatus(statusEl, read ? '标记已读…' : '标记未读…');
    const out = await fetchJson('/api/emails/read-state', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids, read }),
    });
    if (out.notJson) {
      setStatus(statusEl, { error: '接口返回非 JSON', preview: out.textPreview });
      return;
    }
    setStatus(statusEl, out.data || out);
    clearMailSelection();
    await loadList();
  }

  async function applyReadStateSingle(id, read) {
    setStatus(statusEl, read ? '标记已读…' : '标记未读…');
    const out = await fetchJson('/api/emails/' + encodeURIComponent(id) + '/read-state', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ read }),
    });
    if (out.notJson) {
      setStatus(statusEl, { error: '接口返回非 JSON', preview: out.textPreview });
      return;
    }
    setStatus(statusEl, out.data || out);
    await loadList();
  }

  function bindEvents({ onModalRead, onModalUnread }) {
    $('btn-list')?.addEventListener('click', loadList);
    $('tab-all')?.addEventListener('click', () => {
      inboxListMode = 'all';
      $('tab-all')?.classList.add('active');
      $('tab-unread')?.classList.remove('active');
      loadList();
    });
    $('tab-unread')?.addEventListener('click', () => {
      inboxListMode = 'unread';
      $('tab-unread')?.classList.add('active');
      $('tab-all')?.classList.remove('active');
      loadList();
    });
    $('btn-select-all')?.addEventListener('click', selectAllVisible);
    $('btn-select-none')?.addEventListener('click', clearMailSelection);
    $('btn-mark-read')?.addEventListener('click', () => applyReadStateToIds([...selectedEmailIds], true));
    $('btn-mark-unread')?.addEventListener('click', () => applyReadStateToIds([...selectedEmailIds], false));
    $('modal-mark-read')?.addEventListener('click', onModalRead);
    $('modal-mark-unread')?.addEventListener('click', onModalUnread);
  }

  return { loadList, bindEvents, applyReadStateSingle };
}
