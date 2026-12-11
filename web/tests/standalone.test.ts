// Home Screen app links (src/lib/standalone.ts): which clicks leave the app window for Safari's sheet.
// Plain node: `pnpm test` (node --test with type stripping), no DOM.
import { test } from "node:test";
import assert from "node:assert/strict";
import { externalTarget } from "../src/lib/standalone.ts";

const HERE = "https://dash.example.org/code/pipeline";
const link = (href: string, attrs: Record<string, string> = {}) =>
  ({ href, target: attrs.target ?? "", hasAttribute: (n: string) => n in attrs }) as unknown as HTMLAnchorElement;

test("a plain link to another site opens outside the app", () => {
  assert.equal(externalTarget(link("https://git.example.org/repo"), HERE), "https://git.example.org/repo");
  assert.equal(externalTarget(link("http://192.168.10.56:3001/status"), HERE), "http://192.168.10.56:3001/status");
});

test("same-origin links, new-window links, downloads and other schemes stay as they are", () => {
  assert.equal(externalTarget(link("https://dash.example.org/files"), HERE), null);
  assert.equal(externalTarget(link("/outpost.goauthentik.io/start"), HERE), null);
  assert.equal(externalTarget(link("https://git.example.org/", { target: "_blank" }), HERE), null);
  assert.equal(externalTarget(link("https://git.example.org/a.zip", { download: "" }), HERE), null);
  assert.equal(externalTarget(link("obsidian://open?vault=v"), HERE), null);
  assert.equal(externalTarget(link("mailto:me@example.org"), HERE), null);
});
