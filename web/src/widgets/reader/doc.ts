// Reading a text file for the reader panel: the first 2 MB only (a Range request, so a huge log cannot hang
// the tab), its version (filehub's ETag, the if_match of a later save) and its encoding. UTF-8 first; when
// that does not decode, GBK (common for Chinese text from Windows), then UTF-16 when the file has its BOM.
// Only UTF-8 files can be edited: a save always writes UTF-8 and would silently convert anything else.
import { vfetch, fileUrlOf } from "../obsidian-vault";

export const MAX_BYTES = 2 << 20;

export type Enc = "utf-8" | "gbk" | "utf-16le" | "utf-16be";
// noWrite: why filehub would refuse the save (X-Write-Blocked): "trash", or "1" for a skill folder, Claude's
// config or an auto-start path; "" when it would not.
export type Doc = { s: string; p: string; base: string; version: string | null; crlf: boolean; bom: boolean; cut: boolean; enc: Enc; size: number; noWrite: string };

export function decode(buf: Uint8Array, cut: boolean): { text: string; enc: Enc; bom: boolean } {
  if (buf[0] === 0xff && buf[1] === 0xfe) return { text: new TextDecoder("utf-16le").decode(buf), enc: "utf-16le", bom: true };
  if (buf[0] === 0xfe && buf[1] === 0xff) return { text: new TextDecoder("utf-16be").decode(buf), enc: "utf-16be", bom: true };
  const bom = buf[0] === 0xef && buf[1] === 0xbb && buf[2] === 0xbf;
  try {
    // stream: a cut file may end inside a character; that is not a decoding error.
    return { text: new TextDecoder("utf-8", { fatal: true }).decode(buf, { stream: cut }), enc: "utf-8", bom };
  } catch { /* not UTF-8 */ }
  try {
    return { text: new TextDecoder("gbk").decode(buf), enc: "gbk", bom: false };
  } catch { /* no GBK decoder: show UTF-8 with replacement characters */ }
  return { text: new TextDecoder("utf-8").decode(buf), enc: "utf-8", bom };
}

// The body up to `limit` bytes; the rest is not downloaded (a server that ignored Range).
async function readAtMost(r: Response, limit: number): Promise<Uint8Array> {
  if (!r.body) return new Uint8Array(await r.arrayBuffer()).subarray(0, limit);
  const reader = r.body.getReader();
  const parts: Uint8Array[] = [];
  let n = 0;
  while (n < limit) {
    const { done, value } = await reader.read();
    if (done) break;
    parts.push(value);
    n += value.length;
  }
  if (n >= limit) reader.cancel().catch(() => {});
  const out = new Uint8Array(Math.min(n, limit));
  let at = 0;
  for (const part of parts) {
    const take = Math.min(part.length, out.length - at);
    out.set(part.subarray(0, take), at);
    at += take;
    if (at >= out.length) break;
  }
  return out;
}

export async function readDoc(s: string, p: string): Promise<{ doc: Doc; text: string }> {
  const r = await vfetch(fileUrlOf(s, p), { headers: { Range: `bytes=0-${MAX_BYTES - 1}` } });
  const version = (r.headers.get("ETag") || "").replace(/^W\//, "").replace(/"/g, "") || null;
  const noWrite = r.headers.get("X-Write-Blocked") ?? "";
  let buf: Uint8Array = new Uint8Array(0);
  let cut = false;
  let size = 0;
  if (r.status !== 416) { // 416: an empty file
    if (!r.ok) {
      const j = await r.json().catch(() => ({}));
      throw new Error(r.status === 404 ? "这个文件不存在（可能已被移走或删除）"
        : r.status === 403 ? j.error || "这个路径受保护，不能打开" : j.error || `读取失败（${r.status}）`);
    }
    buf = await readAtMost(r, MAX_BYTES + 1);
    if (r.status === 206) {
      const total = Number((r.headers.get("Content-Range") || "").split("/")[1]);
      size = Number.isFinite(total) && total > 0 ? total : buf.length;
      cut = size > buf.length;
    } else size = buf.length;
    if (buf.length > MAX_BYTES) { buf = buf.subarray(0, MAX_BYTES); cut = true; } // a server that ignored Range
  }
  const { text: raw, enc, bom } = decode(buf, cut);
  const crlf = raw.includes("\r\n");
  const text = crlf ? raw.replace(/\r\n/g, "\n") : raw;
  return { doc: { s, p, base: text, version, crlf, bom, cut, enc, size, noWrite }, text };
}

// Read-only storages, from /api/files/storages (cached for the page's life; a failure, including an error
// answer such as a 502 while filehub restarts, is retried next time instead of making every storage read-only).
let storages: Promise<Map<string, boolean>> | null = null;
export function storageReadonly(s: string): Promise<boolean> {
  if (!storages) {
    storages = vfetch("/api/files/storages").then(async (r) => {
      const j = await r.json();
      if (!r.ok || !Array.isArray(j.storages)) throw new Error(`storages: HTTP ${r.status}`);
      return new Map<string, boolean>(j.storages.map((x: { id: string; readonly?: boolean }) => [x.id, x.readonly !== false]));
    });
    storages.catch(() => { storages = null; });
  }
  return storages.then((m) => m.get(s) ?? true, () => true);
}
