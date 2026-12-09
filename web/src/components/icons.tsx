// Line icons drawn for the dashboard (24px grid, currentColor), so nothing is loaded from a CDN.
import type { SVGProps } from "react";

type P = SVGProps<SVGSVGElement> & { size?: number };
const base = (size = 20): SVGProps<SVGSVGElement> => ({
  width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor",
  strokeWidth: 1.8, strokeLinecap: "round", strokeLinejoin: "round",
});

export const IconHome = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M3 10.5 12 3l9 7.5" /><path d="M5 9.5V20h5v-6h4v6h5V9.5" /></svg>
);
export const IconServer = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="3" y="4" width="18" height="7" rx="2" /><rect x="3" y="13" width="18" height="7" rx="2" /><path d="M7 7.5h.01M7 16.5h.01M11 7.5h6M11 16.5h6" /></svg>
);
export const IconCard = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="3" y="5.5" width="18" height="13" rx="2.5" /><path d="M3 10h18M7 15h3" /></svg>
);
// A wallet: the 财富 section in the sidebar (信用卡, 消费建议, 股票).
export const IconWallet = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M19 7V5.5A1.5 1.5 0 0 0 17.5 4H5.5A2.5 2.5 0 0 0 3 6.5v11A2.5 2.5 0 0 0 5.5 20h13a2 2 0 0 0 2-2v-9a2 2 0 0 0-2-2H5.5A2.5 2.5 0 0 1 3 6.5" /><path d="M16.5 13.5h.01" /></svg>
);
export const IconChevron = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="m9 6 6 6-6 6" /></svg>
);
export const IconChart = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M3 20h18" /><path d="m4 15 5-5 4 3 7-7" /><path d="M15 6h5v5" /></svg>
);
// A piggy-bank-like coin with a downward arrow: spending to cut.
export const IconSave = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><circle cx="12" cy="12" r="8.5" /><path d="M12 7.5v7" /><path d="m8.8 11.6 3.2 3.2 3.2-3.2" /></svg>
);
export const IconFolder = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M3 7.5A1.5 1.5 0 0 1 4.5 6H9l2 2h8.5A1.5 1.5 0 0 1 21 9.5v8A1.5 1.5 0 0 1 19.5 19h-15A1.5 1.5 0 0 1 3 17.5z" /></svg>
);
export const IconGauge = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M4 18a8 8 0 1 1 16 0" /><path d="m12 18 4-5" /><path d="M7 18h.01M17 18h.01M12 10h.01" /></svg>
);
export const IconSpark = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M12 3v4M12 17v4M3 12h4M17 12h4" /><path d="m6.5 6.5 2.5 2.5M15 15l2.5 2.5M6.5 17.5 9 15M15 9l2.5-2.5" /></svg>
);
export const IconCode = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="m8 7-5 5 5 5M16 7l5 5-5 5M13.5 4.5l-3 15" /></svg>
);
export const IconBot = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="4" y="8" width="16" height="12" rx="3" /><path d="M12 4v4M9 13h.01M15 13h.01M9.5 17h5" /><path d="M2 13v2M22 13v2" /></svg>
);
export const IconFilm = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="3" y="4" width="18" height="16" rx="2.5" /><path d="M7 4v16M17 4v16M3 9h4M3 15h4M17 9h4M17 15h4" /></svg>
);
export const IconSend = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M4 12 20 4l-6 16-3-7z" /><path d="m11 13 9-9" /></svg>
);
export const IconSearch = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
);
export const IconSidebar = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="3" y="4" width="18" height="16" rx="3" /><path d="M9 4v16" /></svg>
);
export const IconArrow = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M7 17 17 7M9 7h8v8" /></svg>
);
export const IconPin = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21Z" /><circle cx="12" cy="9.5" r="2.5" /></svg>
);
export const IconClose = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><path d="M6 6l12 12M18 6 6 18" /></svg>
);

// Weather glyphs, chosen from WMO codes.
export function WeatherIcon({ code, day = true, size = 28 }: { code: number; day?: boolean; size?: number }) {
  const b = { ...base(size), strokeWidth: 1.6 };
  const sun = (
    <g className="text-amber">
      <circle cx="12" cy="12" r="4" stroke="currentColor" />
      <path stroke="currentColor" d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4" />
    </g>
  );
  const moon = <path className="text-purple" stroke="currentColor" d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />;
  const cloud = (cls = "text-muted") => (
    <path className={cls} stroke="currentColor" d="M7 18h10a4 4 0 0 0 .5-8 5.5 5.5 0 0 0-10.6-1.4A4.5 4.5 0 0 0 7 18Z" />
  );
  if (code === 0) return <svg {...b}>{day ? sun : moon}</svg>;
  if (code <= 2)
    return (
      <svg {...b}>
        <g transform="translate(-3 -3) scale(.75)">{day ? sun : moon}</g>
        <g transform="translate(3 3) scale(.8)">{cloud("text-ink")}</g>
      </svg>
    );
  if (code === 3) return <svg {...b}>{cloud("text-ink")}</svg>;
  if (code <= 48)
    return <svg {...b}><path className="text-muted" stroke="currentColor" d="M4 9h16M3 13h18M5 17h14" /></svg>;
  if (code <= 67 || (code >= 80 && code <= 82))
    return (
      <svg {...b}>
        <g transform="translate(0 -3)">{cloud("text-ink")}</g>
        <path className="text-blue" stroke="currentColor" d="M8 18l-1 3M12 18l-1 3M16 18l-1 3" />
      </svg>
    );
  if (code <= 86)
    return (
      <svg {...b}>
        <g transform="translate(0 -3)">{cloud("text-ink")}</g>
        <path className="text-cyan" stroke="currentColor" d="M8 19.5h.01M12 21h.01M16 19.5h.01" strokeWidth="2.6" />
      </svg>
    );
  return (
    <svg {...b}>
      <g transform="translate(0 -3)">{cloud("text-ink")}</g>
      <path className="text-amber" stroke="currentColor" d="m12 15-2 4h4l-2 4" />
    </svg>
  );
}

export const WMO: Record<number, string> = {
  0: "晴", 1: "晴间多云", 2: "多云", 3: "阴", 45: "雾", 48: "雾凇", 51: "毛毛雨", 53: "毛毛雨", 55: "毛毛雨",
  56: "冻毛毛雨", 57: "冻毛毛雨", 61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "冻雨", 71: "小雪",
  73: "中雪", 75: "大雪", 77: "雪粒", 80: "阵雨", 81: "阵雨", 82: "强阵雨", 85: "阵雪", 86: "阵雪",
  95: "雷雨", 96: "雷雨冰雹", 99: "雷雨冰雹",
};
export const IconLock = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="5" y="10.5" width="14" height="10" rx="2" /><path d="M8 10.5V7.5a4 4 0 0 1 8 0v3M12 15v2" /></svg>
);
export const IconUnlock = ({ size, ...p }: P) => (
  <svg {...base(size)} {...p}><rect x="5" y="10.5" width="14" height="10" rx="2" /><path d="M8 10.5V7.5a4 4 0 0 1 7.6-1.7M12 15v2" /></svg>
);
