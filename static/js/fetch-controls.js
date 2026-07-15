import { $ } from './utils.js';

export function createFetchControls({ fetchJson, setStatus, loadList }) {
  async function doFetch() {
    const btn = $('btn-fetch');
    if (btn) btn.disabled = true;
    setStatus('抓取中…');
    try {
      const out = await fetchJson('/api/fetch', { method: 'POST' });
      if (out.notJson) {
        setStatus({ error: '接口返回非 JSON', http_status: out.status, preview: out.textPreview });
        return;
      }
      setStatus({ http_status: out.status, ...(out.data || {}) });
      await loadList();
    } catch (e) {
      setStatus(String(e));
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function bindEvents() {
    $('btn-fetch')?.addEventListener('click', doFetch);
  }

  return { bindEvents };
}
