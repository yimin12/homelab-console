// A tiny syntax highlighter for the reader panel (loaded on demand, not in the main bundle): a handful of
// regex rules per language family that split the text into classed tokens. React renders them as <span>s;
// nothing is ever put into the page as HTML, so .html and .xml files stay inert source.
export type Tok = [cls: string, text: string];

const C = {
  com: "text-faint italic",
  str: "text-green",
  num: "text-amber",
  kw: "text-violet",
  key: "text-blue",
  tag: "text-blue",
  attr: "text-amber",
  sec: "text-pink",
  add: "text-green",
  del: "text-red",
  meta: "text-cyan",
  err: "text-red",
  warn: "text-amber",
};

const words = (s: string, flags = "") => ({ re: `\\b(?:${s.trim().split(/\s+/).join("|")})\\b`, flags });

const STR_DQ = String.raw`"(?:[^"\\\n]|\\.)*"`;
const STR_SQ = String.raw`'(?:[^'\\\n]|\\.)*'`;
const STR_BT = String.raw`\x60(?:[^\x60\\]|\\.)*\x60`;
const NUM = String.raw`\b(?:0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)\b`;
const BLOCK = String.raw`\/\*[\s\S]*?(?:\*\/|$)`;

const KW_JS = words(`abstract as async await break case catch class const continue debugger declare default delete do else enum export
  extends false finally for from function get if implements import in instanceof interface keyof let new null of private protected
  public readonly return satisfies set static super switch this throw true try type typeof undefined var void while with yield`);
const KW_C = words(`auto bool break case catch char class const constexpr continue default defer delete do double else enum extends
  extern false final finally float fn for func go goto if impl implements import in inline int interface let long loop match mod
  move mut namespace new nil null override package private protected pub public range return select self Self short signed sizeof
  static struct super switch template this throw throws trait true try type typedef union unsafe unsigned use using var virtual
  void volatile where while guard let protocol extension init deinit some any chan map`);
const KW_PY = words(`and as assert async await break class continue def del elif else except False finally for from global if import in
  is lambda None nonlocal not or pass raise return True try while with yield match case self print begin end do then unless until
  module require puts let in rec inherit`);
const KW_SH = words(`if then else elif fi for while until do done case esac in function return local export readonly declare
  set unset shift exit source alias echo cd test true false sudo`);
const KW_SQL = { ...words(`select from where and or not insert into values update set delete create table view index drop alter add
  column primary key foreign references join left right inner outer full on group by order having limit offset as distinct
  union all case when then else end null is in like between exists default unique constraint returning with begin commit
  rollback transaction grant revoke int integer text varchar boolean timestamp date serial bigint true false`), flags: "i" };
const KW_DOCKER = { ...words(`FROM AS RUN CMD LABEL EXPOSE ENV ADD COPY ENTRYPOINT VOLUME USER WORKDIR ARG ONBUILD STOPSIGNAL
  HEALTHCHECK SHELL MAINTAINER`), flags: "" };
const KW_LUA = words(`and break do else elseif end false for function goto if in local nil not or repeat return then true until while`);

type Rule = [cls: string, re: string, flags?: string];
const kw = (cls: string, w: { re: string; flags: string }): Rule => [cls, w.re, w.flags];

const LANGS: Record<string, Rule[]> = {
  js: [["com", String.raw`\/\/[^\n]*`], ["com", BLOCK], ["str", STR_DQ], ["str", STR_SQ], ["str", STR_BT], ["num", NUM], kw("kw", KW_JS)],
  c: [["com", String.raw`\/\/[^\n]*`], ["com", BLOCK], ["meta", String.raw`^[ \t]*#[a-z]+[^\n]*`], ["str", STR_DQ], ["str", STR_SQ], ["str", STR_BT], ["num", NUM], kw("kw", KW_C)],
  py: [["str", String.raw`"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)`], ["com", String.raw`#[^\n]*`], ["str", STR_DQ], ["str", STR_SQ], ["meta", String.raw`^[ \t]*@[\w.]+`], ["num", NUM], kw("kw", KW_PY)],
  sh: [["com", String.raw`(?:^|(?<=\s))#[^\n]*`], ["str", STR_DQ], ["str", STR_SQ], ["meta", String.raw`\$\{[^}\n]*\}|\$[\w@*#?$!-]`], ["num", NUM], kw("kw", KW_SH)],
  docker: [["com", String.raw`^[ \t]*#[^\n]*`], ["str", STR_DQ], ["str", STR_SQ], ["meta", String.raw`\$\{[^}\n]*\}|\$\w+`], kw("kw", KW_DOCKER), kw("kw", KW_SH)],
  json: [["key", String.raw`"(?:[^"\\\n]|\\.)*"(?=\s*:)`], ["str", STR_DQ], ["com", String.raw`\/\/[^\n]*`], ["num", String.raw`-?${NUM}`], ["kw", String.raw`\b(?:true|false|null)\b`]],
  yaml: [["com", String.raw`(?:^|(?<=\s))#[^\n]*`], ["key", String.raw`^[ \t]*(?:- )?[^\s#:'"][^:#\n]*(?=:(?:\s|$))`], ["str", STR_DQ], ["str", STR_SQ],
    ["meta", String.raw`^---$|[&*][\w-]+|![\w!]+`], ["num", NUM], ["kw", String.raw`\b(?:true|false|null|yes|no|on|off)\b`]],
  ini: [["com", String.raw`^[ \t]*[#;][^\n]*`], ["sec", String.raw`^[ \t]*\[[^\]\n]*\]`], ["key", String.raw`^[ \t]*[\w.$-]+(?=[ \t]*[=:])`], ["str", STR_DQ], ["str", STR_SQ], ["num", NUM], ["kw", String.raw`\b(?:true|false|yes|no|on|off)\b`]],
  xml: [["com", String.raw`<!--[\s\S]*?(?:-->|$)`], ["meta", String.raw`<![^>]*>|<\?[\s\S]*?\?>`], ["tag", String.raw`<\/?[A-Za-z][\w:.-]*|\/?>`],
    ["attr", String.raw`\b[\w:.-]+(?==)`], ["str", STR_DQ], ["str", STR_SQ]],
  sql: [["com", String.raw`--[^\n]*`], ["com", BLOCK], ["str", STR_SQ], ["str", STR_DQ], ["num", NUM], kw("kw", KW_SQL)],
  lua: [["com", String.raw`--\[\[[\s\S]*?(?:\]\]|$)|--[^\n]*`], ["str", STR_DQ], ["str", STR_SQ], ["num", NUM], kw("kw", KW_LUA)],
  diff: [["meta", String.raw`^(?:@@[^\n]*|diff [^\n]*|index [^\n]*|\+\+\+ [^\n]*|--- [^\n]*)`], ["add", String.raw`^\+[^\n]*`], ["del", String.raw`^-[^\n]*`]],
  md: [["sec", String.raw`^#{1,6} [^\n]*`], ["str", String.raw`\x60\x60\x60[\s\S]*?(?:\x60\x60\x60|$)|\x60[^\x60\n]+\x60`], ["key", String.raw`\[[^\]\n]*\]\([^)\n]*\)`], ["meta", String.raw`^[ \t]*(?:[-*+]|\d+\.) `]],
  log: [["err", String.raw`\b(?:ERROR|ERR|FATAL|CRITICAL|PANIC|Traceback|Exception|FAILED?)\b[^\n]*`, "i"], ["warn", String.raw`\b(?:WARN|WARNING)\b`, "i"],
    ["num", String.raw`^\s*\[?\d{4}-\d\d-\d\d[T ][\d:.,]+(?:Z|[+-]\d\d:?\d\d)?\]?|\b\d{1,2}:\d\d:\d\d(?:\.\d+)?\b`], ["meta", String.raw`\b(?:INFO|DEBUG|TRACE|NOTICE)\b`]],
};

// One combined regex per language. Case-insensitive rules (SQL keywords, log levels) keep their flag by
// expanding to [xX] classes, so a single "gm" regex covers everything.
const caseless = (re: string) => re.replace(/(\\.)|([A-Za-z])/g, (m, esc, ch) => (esc ? m : `[${ch.toLowerCase()}${ch.toUpperCase()}]`));
const compiled = new Map<string, { re: RegExp; cls: string[] }>();
function compile(lang: string) {
  let c = compiled.get(lang);
  if (c) return c;
  const rules = LANGS[lang] ?? [];
  c = { re: new RegExp(rules.map(([, re, f]) => `(${f?.includes("i") ? caseless(re) : re})`).join("|") || "(?!)", "gm"), cls: rules.map(([cls]) => C[cls as keyof typeof C]) };
  compiled.set(lang, c);
  return c;
}

/** Splits text into [className, text] tokens ("" = plain). */
export function tokenize(text: string, lang: string): Tok[] {
  const out: Tok[] = [];
  if (!LANGS[lang]) return [["", text]];
  const { re, cls } = compile(lang);
  re.lastIndex = 0;
  let at = 0;
  let m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    if (m[0] === "") { re.lastIndex++; continue; }
    let g = 1;
    while (g < m.length && m[g] === undefined) g++;
    if (m.index > at) out.push(["", text.slice(at, m.index)]);
    out.push([cls[g - 1] ?? "", m[0]]);
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push(["", text.slice(at)]);
  return out;
}
