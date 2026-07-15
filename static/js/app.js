import { fetchJson } from './api-client.js';
import { createChatModule } from './chat.js';
import { createFetchControls } from './fetch-controls.js';
import { createInboxModule } from './inbox.js';
import { createModalModule } from './modal.js';
import { $, setStatus as setStatusRaw } from './utils.js';

const statusEl = $('status');
const setStatus = (v) => setStatusRaw(statusEl, v);

const modalModule = createModalModule({ fetchJson });
const inboxModule = createInboxModule({ fetchJson, statusEl, openDetail: modalModule.openDetail });
const chatModule = createChatModule({
  fetchJson,
  setStatus,
  historyStorageKey: 'rmfm_chat_history_shared_v1',
  promptStorageKey: 'rmfm_prompt_mail',
  promptInputId: null,
  promptLabel: 'MailPage 专属 Prompt',
});
const fetchControls = createFetchControls({ fetchJson, setStatus, loadList: inboxModule.loadList });

inboxModule.bindEvents({
  onModalRead: async () => {
    const id = modalModule.getCurrentId();
    if (id != null) {
      await inboxModule.applyReadStateSingle(id, true);
      await modalModule.openDetail(id);
    }
  },
  onModalUnread: async () => {
    const id = modalModule.getCurrentId();
    if (id != null) {
      await inboxModule.applyReadStateSingle(id, false);
      await modalModule.openDetail(id);
    }
  },
});
chatModule.bindEvents();
fetchControls.bindEvents();

$('modal-ai-summarize')?.addEventListener('click', async () => {
  const id = modalModule.getCurrentId();
  if (id == null) return;
  const out = await fetchJson('/api/ai/summarize/' + encodeURIComponent(id), { method: 'POST' });
  setStatus(out.data || out);
  await inboxModule.loadList();
  await modalModule.openDetail(id);
});

$('modal-copy-ai')?.addEventListener('click', async () => {
  const id = modalModule.getCurrentId();
  if (id == null) return;
  const r = await fetch('/api/emails/' + encodeURIComponent(id) + '/ai-context');
  const t = await r.text();
  await navigator.clipboard.writeText(t);
  setStatus({ copied: true, bytes: t.length });
});

$('modal-close')?.addEventListener('click', modalModule.closeModal);
$('modal')?.addEventListener('click', (ev) => {
  if (ev.target === $('modal')) modalModule.closeModal();
});

inboxModule.loadList();
