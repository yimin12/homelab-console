// Formatting shared by the AI page widgets.
export const NODE_COLORS = ["#8771f6", "#759eff", "#ec8cff", "#c4b8ff", "#4fc3f7", "#ffb454"];

export const usd = (v: number) => "$" + (v || 0).toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

export function tok(v: number) {
  const a = Math.abs(v || 0);
  if (a >= 1e9) return (v / 1e9).toFixed(1) + "B";
  if (a >= 1e6) return (v / 1e6).toFixed(1) + "M";
  if (a >= 1e3) return (v / 1e3).toFixed(1) + "k";
  return String(Math.round(v || 0));
}

export function ago(iso: string | number) {
  const t = typeof iso === "number" ? iso * 1000 : Date.parse(iso);
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 60) return "刚刚";
  if (s < 3600) return `${Math.floor(s / 60)} 分钟前`;
  if (s < 86400) return `${Math.floor(s / 3600)} 小时前`;
  return `${Math.floor(s / 86400)} 天前`;
}

export function dur(a: string, b: string | null) {
  if (!b) return "";
  const s = Math.max(0, (Date.parse(b) - Date.parse(a)) / 1000);
  return s < 60 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m${Math.round(s % 60)}s`;
}

export const nyTime = (epoch: number) =>
  new Date(epoch * 1000).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", timeZone: "America/New_York" });
