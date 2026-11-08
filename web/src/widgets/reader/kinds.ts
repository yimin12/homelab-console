// Which files the reader panel (panel.tsx) opens, and as what. Anything else keeps the 文件 page's old
// preview dialog (download only).
import { VAULT } from "../obsidian-vault";

export type ReaderKind = "note" | "markdown" | "text" | "csv" | "pdf" | "image" | "video" | "audio";

const TEXT = new Set([
  "txt", "text", "log", "out", "json", "jsonc", "json5", "ndjson", "jsonl", "yaml", "yml", "toml", "ini", "conf", "cfg",
  "properties", "xml", "html", "htm", "xhtml", "css", "scss", "less", "srt", "vtt", "tex", "bib", "rst", "adoc",
  "py", "pyi", "ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs", "go", "rs", "sh", "bash", "zsh", "fish", "swift",
  "java", "kt", "kts", "gradle", "c", "cc", "cpp", "cxx", "h", "hh", "hpp", "m", "mm", "sql", "rb", "php", "lua", "pl",
  "r", "cs", "scala", "dart", "vue", "svelte", "tf", "hcl", "nix", "diff", "patch", "dockerfile", "containerfile", "mk",
  "service", "timer", "socket", "rules", "lock",
]);
const NAMES = new Set(["dockerfile", "containerfile", "makefile", "justfile", "caddyfile", "readme", "license", "changelog", "vagrantfile",
  ".gitignore", ".dockerignore", ".editorconfig", ".gitattributes", ".npmrc"]);
const IMAGE = new Set(["jpg", "jpeg", "png", "gif", "webp", "avif", "bmp", "svg", "heic", "ico"]);
const VIDEO = new Set(["mp4", "webm", "mov", "m4v", "mkv"]);
const AUDIO = new Set(["mp3", "m4a", "flac", "wav", "ogg", "aac", "opus"]);

export const baseName = (p: string) => p.split("/").pop() ?? p;
export const extOf = (p: string) => {
  const n = baseName(p).toLowerCase();
  const i = n.lastIndexOf(".");
  return i > 0 ? n.slice(i + 1) : "";
};

export function readerKind(s: string, p: string): ReaderKind | null {
  const name = baseName(p).toLowerCase();
  const e = extOf(p);
  if (s === VAULT && (e === "md" || e === "canvas")) return "note";
  if (e === "md" || e === "markdown") return "markdown";
  if (e === "csv" || e === "tsv") return "csv";
  if (e === "pdf") return "pdf";
  if (IMAGE.has(e)) return "image";
  if (VIDEO.has(e)) return "video";
  if (AUDIO.has(e)) return "audio";
  if (TEXT.has(e) || NAMES.has(name) || /^(docker|container)file\./.test(name)) return "text";
  return null;
}

export const canRead = (s: string, p: string) => readerKind(s, p) !== null;
export const editableKind = (k: ReaderKind) => k === "note" || k === "markdown" || k === "text" || k === "csv";

// The language the highlighter (highlight.ts) uses for a file.
export function langOf(p: string): string {
  const name = baseName(p).toLowerCase();
  if (/^(docker|container)file/.test(name) || /\.(dockerfile|containerfile)$/.test(name)) return "docker";
  if (name === "makefile" || name === "justfile" || name.startsWith(".git") || name.endsWith("ignore")) return "sh";
  if (name === ".editorconfig" || name === ".npmrc") return "ini";
  const e = extOf(p);
  if (["ts", "tsx", "mts", "cts", "js", "jsx", "mjs", "cjs", "vue", "svelte"].includes(e)) return "js";
  if (["go", "rs", "swift", "java", "kt", "kts", "gradle", "c", "cc", "cpp", "cxx", "h", "hh", "hpp", "m", "mm", "cs", "scala", "dart", "css", "scss", "less", "php"].includes(e)) return "c";
  if (["py", "pyi", "rb", "pl", "r", "nix", "tf", "hcl"].includes(e)) return "py";
  if (["sh", "bash", "zsh", "fish", "mk"].includes(e)) return "sh";
  if (["json", "jsonc", "json5", "ndjson", "jsonl"].includes(e)) return "json";
  if (["yaml", "yml"].includes(e)) return "yaml";
  if (["toml", "ini", "conf", "cfg", "properties", "service", "timer", "socket", "lock"].includes(e)) return "ini";
  if (["xml", "html", "htm", "xhtml"].includes(e)) return "xml";
  if (e === "sql") return "sql";
  if (e === "lua") return "lua";
  if (e === "diff" || e === "patch") return "diff";
  if (e === "md" || e === "markdown") return "md";
  if (e === "log" || e === "out") return "log";
  return "plain";
}
