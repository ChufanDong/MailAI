export async function fetchJson(url, options) {
  const r = await fetch(url, options);
  const text = await r.text();
  try {
    const data = text ? JSON.parse(text) : null;
    return { ok: r.ok, status: r.status, data };
  } catch (_e) {
    return { ok: false, status: r.status, notJson: true, textPreview: text.slice(0, 500) };
  }
}
