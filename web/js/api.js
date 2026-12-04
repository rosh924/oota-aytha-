// HTTP client for the FastAPI backend (/api). askStream reads the NDJSON trace stream.

async function errorText(res) {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
    if (Array.isArray(body.detail)) return body.detail.map((d) => `${(d.loc || []).slice(1).join(".")}: ${d.msg}`).join("; ");
  } catch { /* not JSON */ }
  return `${res.status} ${res.statusText}`;
}

export async function api(path, opts = {}) {
  const isForm = opts.body instanceof FormData;
  const init = { ...opts, headers: { ...(opts.body && !isForm ? { "Content-Type": "application/json" } : {}), ...(opts.headers || {}) } };
  if (init.body && typeof init.body !== "string" && !isForm) init.body = JSON.stringify(init.body);
  const res = await fetch(`/api${path}`, init);
  if (!res.ok) throw new Error(await errorText(res));
  return res.status === 204 ? null : res.json();
}

/** POST /api/ask/stream and call onItem for each NDJSON line: status | event | answer | error. */
export async function askStream(message, userId, onItem) {
  const res = await fetch("/api/ask/stream", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message, user_id: userId }),
  });
  if (!res.ok) throw new Error(await errorText(res));
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i).trim();
      buf = buf.slice(i + 1);
      if (line) onItem(JSON.parse(line));
    }
  }
  if (buf.trim()) onItem(JSON.parse(buf));
}

export const searchPlaces = (filters) => api("/places/search", { method: "POST", body: filters });
