// The Obsidian vault (storage nas-obsidian) as the notes panel sees it: every read, write and lookup goes
// same-origin to this dashboard's /api/files (the filehub proxy) with the dashboard's own login cookie.
// Nothing here talks to obsidian.dev or auth.dev.
//
// A request whose answer is a redirect (Authentik's outpost sends one when the session ran out: with
// redirect "manual" fetch gives an opaque redirect), a 401, or an HTML page instead of JSON or file data
// throws Expired; the panel then offers 「登录已过期 · 重新登录」. A file that is itself HTML (the reader shows
// .html as source) comes from filehub with a Content-Disposition header, which a login page never has.
//
// The reader panel (reader/panel.tsx) uses vfetch, the drafts and relogin for every storage, not only the
// vault.

export const VAULT = "nas-obsidian";

export class Expired extends Error {
  constructor() {
    super("登录已过期");
  }
}

const expiredListeners = new Set<() => void>();
export const onExpired = (f: () => void) => {
  expiredListeners.add(f);
  return () => { expiredListeners.delete(f); };
};

export async function vfetch(url: string, init: RequestInit = {}): Promise<Response> {
  let r: Response;
  try {
    r = await fetch(url, { ...init, redirect: "manual", credentials: "same-origin", cache: "no-store" });
  } catch {
    throw new Error("连不上看板后端");
  }
  const html = /text\/html/i.test(r.headers.get("Content-Type") || "") && !r.headers.get("Content-Disposition");
  if (r.type === "opaqueredirect" || r.status === 401 || (r.status >= 300 && r.status < 400) || html) {
    expiredListeners.forEach((f) => f());
    throw new Expired();
  }
  return r;
}

export const fileUrlOf = (s: string, p: string, dl = false) => `/api/files/file?${new URLSearchParams({ s, p, ...(dl ? { dl: "1" } : {}) })}`;
export const fileUrl = (p: string) => fileUrlOf(VAULT, p);
export const dirOf = (p: string) => p.split("/").slice(0, -1).join("/");
export const baseOf = (p: string) => p.split("/").pop() ?? p;
export const isNote = (p: string) => /\.(md|canvas)$/i.test(p);
export const isImage = (p: string) => /\.(png|jpe?g|gif|webp|svg|bmp|avif)$/i.test(p);

// "a/./b/../c" -> "a/c"; null when it climbs above the vault root.
export function normalize(p: string): string | null {
  const out: string[] = [];
  for (const part of p.split("/")) {
    if (!part || part === ".") continue;
    if (part === "..") {
      if (!out.length) return null;
      out.pop();
    } else out.push(part);
  }
  return out.join("/");
}

// ---------------------------------------------------------------- lookups, cached for a minute

const TTL = 60_000;
const lists = new Map<string, { at: number; names: Promise<string[]> }>();
const searches = new Map<string, { at: number; paths: Promise<string[]> }>();

export function forgetLookups() {
  lists.clear();
  searches.clear();
  resolved.clear();
}

// The file names in a folder of the vault ([] when it does not exist).
function listNames(dir: string): Promise<string[]> {
  const hit = lists.get(dir);
  if (hit && Date.now() - hit.at < TTL) return hit.names;
  const names = vfetch(`/api/files/list?${new URLSearchParams({ s: VAULT, p: dir })}`)
    .then(async (r) => (r.ok ? ((await r.json()).entries as { name: string; dir: boolean }[]).filter((e) => !e.dir).map((e) => e.name) : []));
  names.catch(() => lists.delete(dir));
  lists.set(dir, { at: Date.now(), names });
  return names;
}

// Files anywhere in the vault named `name` (any case), shortest path first; from filehub's name index.
function findByName(name: string): Promise<string[]> {
  const key = name.toLowerCase();
  const hit = searches.get(key);
  if (hit && Date.now() - hit.at < TTL) return hit.paths;
  const paths = vfetch(`/api/files/search?${new URLSearchParams({ q: name, s: VAULT })}`)
    .then(async (r) => {
      if (!r.ok) return [];
      const hits = (await r.json()).hits as { storage: string; path: string; dir: boolean }[];
      return hits.filter((h) => h.storage === VAULT && !h.dir && baseOf(h.path).toLowerCase() === key)
        .map((h) => h.path).sort((a, b) => a.split("/").length - b.split("/").length || a.length - b.length || a.localeCompare(b));
    });
  paths.catch(() => searches.delete(key));
  searches.set(key, { at: Date.now(), paths });
  return paths;
}

async function exists(path: string): Promise<string | null> {
  const dir = dirOf(path);
  const name = baseOf(path);
  const names = await listNames(dir);
  const real = names.includes(name) ? name : names.find((n) => n.toLowerCase() === name.toLowerCase());
  return real ? (dir ? `${dir}/${real}` : real) : null;
}

const resolved = new Map<string, Promise<string | null>>();

/** A link target to a file of the vault, or null when there is none.
 *  wiki: [[target]] (Obsidian's rules: a path from the vault root, a name without extension is a .md note,
 *  #heading and ^block are ignored); otherwise a Markdown link/image path, tried relative to the note first.
 *  Then any file of that name in the vault (shortest path). */
export function resolveLink(target: string, noteDir: string, wiki: boolean): Promise<string | null> {
  const key = `${wiki ? "w" : "m"}\u0000${noteDir}\u0000${target}`;
  let hit = resolved.get(key);
  if (!hit) {
    hit = doResolve(target, noteDir, wiki);
    resolved.set(key, hit);
    hit.catch(() => resolved.delete(key));
    setTimeout(() => resolved.delete(key), TTL);
  }
  return hit;
}

async function doResolve(raw: string, noteDir: string, wiki: boolean): Promise<string | null> {
  let t = raw.trim();
  if (wiki) t = t.split("#")[0].split("^")[0].trim();
  else t = t.split("#")[0].trim();
  if (!t || t.length > 1024) return null;
  if (!/\.[a-z0-9]{1,8}$/i.test(baseOf(t))) t += ".md";
  const rooted = t.startsWith("/");
  const fromRoot = normalize(t);
  const fromNote = rooted ? null : normalize(`${noteDir}/${t}`);
  const order = rooted ? [fromRoot] : wiki && !/^\.\.?\//.test(t) ? [fromRoot, fromNote] : [fromNote, fromRoot];
  const tried = new Set<string>();
  for (const c of order) {
    if (c === null || tried.has(c)) continue;
    tried.add(c);
    const real = await exists(c);
    if (real) return real;
  }
  // By name anywhere in the vault; a target with folders must match its tail.
  const tail = (fromRoot ?? t).toLowerCase();
  const hits = await findByName(baseOf(t));
  return hits.find((p) => !tail.includes("/") || p.toLowerCase().endsWith("/" + tail) || p.toLowerCase() === tail) ?? null;
}

// ---------------------------------------------------------------- unsaved text across a re-login

const DRAFT = "dashboard.obsidian-draft";
export type Draft = { s: string; p: string; text: string; version: string | null; base: string; crlf: boolean; bom: boolean; at: number };

export function saveDraft(d: Draft) {
  try {
    sessionStorage.setItem(DRAFT, JSON.stringify(d));
    return true;
  } catch {
    return false;
  }
}

export function takeDraft(): Draft | null {
  try {
    const j = JSON.parse(sessionStorage.getItem(DRAFT) || "null");
    if (j && typeof j.p === "string" && typeof j.text === "string" && Date.now() - (Number(j.at) || 0) < 86_400_000)
      return { s: typeof j.s === "string" && j.s ? j.s : VAULT, p: j.p, text: j.text, version: typeof j.version === "string" ? j.version : null,
               base: typeof j.base === "string" ? j.base : "", crlf: j.crlf === true, bom: j.bom === true, at: Number(j.at) };
  } catch { /* blocked storage or bad JSON: nothing to restore */ }
  return null;
}

export function dropDraft() {
  try {
    sessionStorage.removeItem(DRAFT);
  } catch { /* nothing to do */ }
}

export function relogin() {
  window.location.href = `/outpost.goauthentik.io/start?rd=${encodeURIComponent(window.location.href)}`;
}
