// The 巡检 tab's action lines (src/widgets/infra/doctor-action.ts): an approved action whose result never came
// back (the hub marks it unknown after 10 minutes) says so, instead of looking like a plain failure.
import { test } from "node:test";
import assert from "node:assert/strict";
import { actionView } from "../src/widgets/infra/doctor-action.ts";

const base = { ts: 0, label: "restart_pod(db, pg-0)", ok: false, result: "" };

test("an unknown result asks the reader to check", () => {
  assert.deepEqual(actionView({ ...base, unknown: true, result: "结果未知，请检查" }), { mark: "?", tone: "text-amber", text: "结果未知，请检查" });
});

test("done, refused, skipped and failed keep their marks", () => {
  assert.equal(actionView({ ...base, ok: true, result: "已删除" }).mark, "✓");
  assert.equal(actionView({ ...base, forbidden: true, result: "403" }).tone, "text-red");
  assert.equal(actionView({ ...base, skipped: true, result: "目标变了" }).mark, "⏭");
  assert.deepEqual(actionView({ ...base, result: "失败" }), { mark: "✗", tone: "text-faint", text: "失败" });
});
