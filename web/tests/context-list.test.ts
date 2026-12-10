// 上下文 list layout (src/widgets/ai/contextList.ts): merging identical items across hosts and the
// category / resident-token order. Plain node: `pnpm test` (node --test with type stripping), no dependencies.
import { test } from "node:test";
import assert from "node:assert/strict";
import { organize, type ListItem } from "../src/widgets/ai/contextList.ts";

let next = 1;
const it = (host: string, kind: string, name: string, sha: string | null, resident = 0, extra: Partial<ListItem> = {}): ListItem =>
  ({ id: next++, host, kind, name, sha, status: "ok", resident_tokens: resident, pending_op: null, ...extra });

test("identical items on several hosts become one row with host chips, mbp first", () => {
  const items = [
    it("orca02", "skill", "grill-me", "s1", 40),
    it("orca01", "skill", "grill-me", "s1", 40),
    it("mbp", "skill", "grill-me", "s1", 40),
    it("orca01", "skill", "grill-me", "s2", 40),   // different content: its own row
    it("mbp", "agent", "grill-me", "s1", 40),      // different kind: its own row
  ];
  const groups = organize(items, true);
  const skills = groups.find((g) => g.kind === "skill")!.rows;
  assert.equal(skills.length, 2);
  const merged = skills.find((r) => r.hosts.length === 3)!;
  assert.deepEqual(merged.hosts, ["mbp", "orca01", "orca02"]);
  assert.equal(merged.item.host, "mbp");  // the row opens the mbp copy
  assert.equal(merged.ids.length, 3);
  assert.deepEqual(skills.find((r) => r.hosts.length === 1)!.hosts, ["orca01"]);
});

test("one host selected (merge off): nothing is merged", () => {
  const items = [it("mbp", "skill", "a", "s", 1), it("orca01", "skill", "a", "s", 1)];
  assert.equal(organize(items, false)[0].rows.length, 2);
});

test("blocked files and files without a sha are never merged", () => {
  const items = [
    it("mbp", "memory", "m", null), it("orca01", "memory", "m", null),
    it("mbp", "instructions", "c", "x", 0, { status: "blocked" }), it("orca01", "instructions", "c", "x", 0, { status: "blocked" }),
  ];
  const g = organize(items, true);
  assert.equal(g.find((x) => x.kind === "memory")!.rows.length, 2);
  assert.equal(g.find((x) => x.kind === "instructions")!.rows.length, 2);
});

test("a copy with a waiting edit keeps its own row", () => {
  const items = [it("mbp", "skill", "a", "s"), it("orca01", "skill", "a", "s", 0, { pending_op: { id: 9, action: "delete" } })];
  const rows = organize(items, true)[0].rows;
  assert.equal(rows.length, 2);
  assert.deepEqual(rows.find((r) => r.item.host === "orca01")!.item.pending_op, { id: 9, action: "delete" });
  assert.equal(rows.find((r) => r.item.host === "mbp")!.item.pending_op, null);
});

test("copies differing in scope or read-only flag, or on the same host, are not merged", () => {
  const items = [
    it("mbp", "agent", "reviewer", "s", 0, { scope: "project-a" }),
    it("mbp", "agent", "reviewer", "s", 0, { scope: "project-b" }),
    it("mbp", "skill", "x", "t", 0, { scope: "global", readonly: true }),
    it("orca01", "skill", "x", "t", 0, { scope: "global", readonly: false }),
    it("mbp", "skill", "y", "u", 0, { scope: "global" }),
    it("mbp", "skill", "y", "u", 0, { scope: "global" }),
    it("orca01", "skill", "y", "u", 0, { scope: "global" }),
  ];
  const g = organize(items, true);
  assert.equal(g.find((x) => x.kind === "agent")!.rows.length, 2);
  const skills = g.find((x) => x.kind === "skill")!.rows;
  assert.equal(skills.filter((r) => r.item.name === "x").length, 2);
  const y = skills.filter((r) => r.item.name === "y");
  assert.equal(y.length, 2);  // the second mbp copy stays separate; orca01 merges into the first
  assert.deepEqual(y.map((r) => r.hosts.length).sort(), [1, 2]);
});

test("groups in category order; inside, resident tokens desc then name", () => {
  const items = [
    it("mbp", "tools", "tools", "t"), it("cluster", "prompt", "p", "p"), it("mbp", "memory", "m", "m"),
    it("mbp", "agent", "ag", "a", 5), it("mbp", "skill", "zeta", "z", 50), it("mbp", "skill", "beta", "b", 50),
    it("mbp", "skill", "alpha", "a", 10), it("mbp", "memory_index", "MEMORY.md", "i", 70), it("mbp", "instructions", "CLAUDE.md", "c", 900),
  ];
  const g = organize(items, true);
  assert.deepEqual(g.map((x) => x.kind), ["instructions", "memory_index", "skill", "agent", "memory", "prompt", "tools"]);
  assert.deepEqual(g.find((x) => x.kind === "skill")!.rows.map((r) => r.item.name), ["beta", "zeta", "alpha"]);
});
