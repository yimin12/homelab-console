// 上下文 list layout, kept free of React so web/tests/context-list.test.ts can run it under plain node.
//
// In the 全部主机 view an item that is identical on several hosts (same kind, name and sha) is one row with a chip
// per host; the row opens the copy on the first host in HOST_ORDER (mbp first). Every view groups rows by
// kind in KIND_ORDER and, inside a group, sorts by resident tokens (desc), then name.

export type ListItem = {
  id: number; host: string; kind: string; name: string; sha: string | null; status: string;
  resident_tokens: number; pending_op?: { id: number; action: string } | null;
};
export type ListRow<T extends ListItem> = { item: T; hosts: string[]; ids: number[] };
export type ListGroup<T extends ListItem> = { kind: string; rows: ListRow<T>[] };

export const HOST_ORDER = ["mbp", "orca01", "orca02", "cluster"];
export const KIND_ORDER = ["instructions", "memory_index", "skill", "agent", "memory", "prompt", "tools"];

const rank = (order: string[], v: string) => { const i = order.indexOf(v); return i < 0 ? order.length : i; };
export const hostCmp = (a: string, b: string) => rank(HOST_ORDER, a) - rank(HOST_ORDER, b) || a.localeCompare(b);

export function organize<T extends ListItem>(items: T[], merge: boolean): ListGroup<T>[] {
  const rows: ListRow<T>[] = [];
  const byKey = new Map<string, ListRow<T>>();
  for (const it of [...items].sort((a, b) => hostCmp(a.host, b.host) || a.id - b.id)) {
    // Only files whose content is known to match (a blocked file has no sha to compare) are merged.
    const key = merge && it.sha && it.status === "ok" ? `${it.kind}\u0000${it.name}\u0000${it.sha}` : null;
    const same = key ? byKey.get(key) : undefined;
    if (same) {
      if (!same.hosts.includes(it.host)) same.hosts.push(it.host);
      same.ids.push(it.id);
      // A waiting edit on any copy shows on the merged row.
      if (!same.item.pending_op && it.pending_op) same.item = { ...same.item, pending_op: it.pending_op };
      continue;
    }
    const row = { item: it, hosts: [it.host], ids: [it.id] };
    rows.push(row);
    if (key) byKey.set(key, row);
  }
  const groups = new Map<string, ListRow<T>[]>();
  for (const r of rows) {
    const g = groups.get(r.item.kind);
    if (g) g.push(r); else groups.set(r.item.kind, [r]);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => rank(KIND_ORDER, a) - rank(KIND_ORDER, b) || a.localeCompare(b))
    .map(([kind, rs]) => ({
      kind,
      rows: rs.sort((a, b) => b.item.resident_tokens - a.item.resident_tokens || a.item.name.localeCompare(b.item.name)
        || hostCmp(a.item.host, b.item.host)),
    }));
}
