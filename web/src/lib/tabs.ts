// Page tabs share their URLs with the router and the tab bar.
export const PAGE_TABS = {
  home: [["apps", "应用"], ["media", "媒体"], ["local", "天气与城市"]],
  res: [["overview", "总览"], ["hosts", "主机明细"]],
  cards: [["overview", "总览"], ["benefits", "卡片权益"], ["alerts", "消费提醒"]],
  spend: [["advice", "建议"], ["budget", "预算"], ["monthly", "按月"]],
  stocks: [["overview", "总览"], ["holdings", "持仓"], ["accounts", "账户"]],
  ai: [["command", "指挥"], ["running", "进行中"], ["usage", "用量"], ["dev", "开发"], ["context", "上下文"]],
  infra: [["proxmox", "Proxmox"], ["kubernetes", "Kubernetes"], ["storage", "存储"], ["health", "健康"]],
  code: [["contributions", "贡献"], ["pipeline", "流水线"]],
} as const;

export type Tab = readonly [id: string, label: string];
