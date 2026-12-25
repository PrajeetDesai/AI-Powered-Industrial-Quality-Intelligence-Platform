import { API_PORT } from "../config.js";

export const API_BASE = `${location.protocol}//${location.hostname}:${API_PORT}`;

export class ApiError extends Error {
  constructor(message, status, data) { super(message); this.status = status; this.data = data; }
}

const underway = new Map(); // identical reads that are still running share one request
const early = new Map(); // answers a page asked for before it needs them
let signIn = null;
/** The page frame registers the dialog that asks for the access key. */
export const onSignIn = (fn) => { signIn = fn; };

function url(path, query) {
  const u = new URL(API_BASE + path);
  for (const [k, v] of Object.entries(query || {})) if (v !== "" && v != null) u.searchParams.set(k, v);
  return u;
}

function message(data, status) {
  const d = data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((e) => `${(e.loc || []).filter((x) => x !== "body").join(" › ")}: ${e.msg.replace(/^Value error, /, "")}`).join("; ");
  if (d?.message) return `${d.message} ${(d.issues || []).slice(0, 3).map((i) => i.reason).join("; ")}`;
  return `Request failed (${status}).`;
}

async function send(path, method, body, query, again = false) {
  const init = { method, headers: {}, credentials: "include" };
  if (method === "GET") init.signal = AbortSignal.timeout(60000);
  if (body instanceof FormData) init.body = body;
  else if (body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
  let res;
  try { res = await fetch(url(path, query), init); }
  catch (e) {
    if (e.name === "TimeoutError") throw new ApiError("The backend did not answer within a minute. Try again.", 0);
    document.body.dataset.offline = "1";
    throw new ApiError(`The backend on port ${API_PORT} is not reachable. Start it with: python run.py`, 0);
  }
  delete document.body.dataset.offline;
  const data = await res.json().catch(() => null);
  if (res.status === 401 && signIn && path !== "/api/session") {
    if (again) throw new ApiError("The browser did not keep the sign-in. Allow cookies for this address.", 401);
    await signIn();
    return send(path, method, body, query, true);
  }
  if (!res.ok) throw new ApiError(message(data, res.status), res.status, data);
  return data;
}

export function api(path, { method = "GET", body, query } = {}) {
  if (method !== "GET") { early.clear(); return send(path, method, body, query); }
  const key = url(path, query).href, ready = early.get(key);
  if (ready) { early.delete(key); return ready; }
  if (!underway.has(key)) underway.set(key, send(path, method, body, query).finally(() => underway.delete(key)));
  return underway.get(key);
}

/** Asks for something that the page needs in a moment. The next api() call with the same address gets this answer, so requests run side by side instead of one after the other. */
export function ahead(path, query) {
  const key = url(path, query).href, answer = api(path, { query });
  answer.catch(() => { /* whoever needs the answer reports the problem */ });
  early.set(key, answer);
  setTimeout(() => { if (early.get(key) === answer) early.delete(key); }, 15000); // nobody needed it, and later it would be out of date
}

export const fileUrl = (path, query) => url(path, query).href;
export const batchPath = (id, sub = "") => `/api/batches/${encodeURIComponent(id)}${sub}`;

/** How many open anomalies are critical, high and warnings. The summary counts acknowledged ones by severity too, so with any of those the open ones are counted apart. */
export async function openLevels({ open, by_severity: all }) {
  if (all.critical + all.high + all.warning === open) return all;
  const [critical, high] = await Promise.all(["critical", "high"].map(async (severity) => (await api("/api/anomalies", { query: { acknowledged: false, severity, page_size: 1 } })).total));
  return { critical, high, warning: Math.max(0, open - critical - high) };
}
