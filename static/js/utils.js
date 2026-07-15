export function $(id) {
  return document.getElementById(id);
}

export function setStatus(statusEl, t) {
  if (!statusEl) return;
  statusEl.textContent = typeof t === 'string' ? t : JSON.stringify(t, null, 2);
}

export function escapeHtml(s) {
  const m = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };
  return String(s).replace(/[&<>"']/g, (c) => m[c] || c);
}

export function sanitizeHref(href) {
  const h = String(href).trim();
  if (!(/^https?:\/\//i.test(h) || /^mailto:/i.test(h))) return '#';
  return h.replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;');
}

export function renderCleanedBody(text) {
  const t = String(text ?? '');
  const re = /\[([^\]]*)\]\(([^)]*)\)/g;
  const parts = [];
  let last = 0;
  let m;
  while ((m = re.exec(t)) !== null) {
    if (m.index > last) parts.push(escapeHtml(t.slice(last, m.index)));
    const label = escapeHtml(m[1]);
    const hrefAttr = sanitizeHref(m[2]);
    parts.push(hrefAttr === '#' ? escapeHtml(m[0]) : '<a href="' + hrefAttr + '" target="_blank" rel="noopener noreferrer">' + label + '</a>');
    last = m.index + m[0].length;
  }
  parts.push(escapeHtml(t.slice(last)));
  return parts.join('');
}

export function fmtSydney(isoOrStr) {
  if (isoOrStr == null || isoOrStr === '') return '—';
  const raw = String(isoOrStr).trim();
  let ms = Date.parse(raw);
  if (Number.isNaN(ms) && raw.length >= 10) ms = Date.parse(raw.replace(' ', 'T'));
  if (Number.isNaN(ms)) return raw;
  return new Date(ms).toLocaleString('zh-CN', {
    timeZone: 'Australia/Sydney',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
}

export function kv(k, v) {
  return '<div class="kv"><span class="k">' + escapeHtml(k) + '</span><span class="v">' + escapeHtml(v) + '</span></div>';
}

export function formatAiJson(text) {
  try {
    return '<pre>' + escapeHtml(JSON.stringify(JSON.parse(text), null, 2)) + '</pre>';
  } catch {
    return '<pre>' + escapeHtml(text || '') + '</pre>';
  }
}
