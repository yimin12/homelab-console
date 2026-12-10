// Run after building web/. PLAYWRIGHT_PATH names an installed Playwright module.
// HOME_QA_FIXTURES points to the existing QA topic JSON snapshots.
const assert = require("node:assert/strict");
const { spawn } = require("node:child_process");
const { once } = require("node:events");
const http = require("node:http");
const path = require("node:path");
const { chromium } = require(process.env.PLAYWRIGHT_PATH || "playwright");

const selected = new Set((process.argv[2] || "H1").split(","));
const shots = process.env.HOME_QA_SHOTS;
const tag = process.env.HOME_QA_TAG || "test";
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
async function until(predicate, message, timeout = 10_000) {
  const end = Date.now() + timeout;
  do {
    if (await predicate()) return;
    await delay(50);
  } while (Date.now() < end);
  assert.fail(message);
}
let backend, port, blocked = false, expired = false, failures = 0;
let streamRequests = 0, expiredProbes = 0;
async function startBackend() {
  backend = spawn(process.env.HOME_QA_PYTHON || "python3", [
    path.join(__dirname, "home-fixture.py"), process.env.HOME_QA_FIXTURES,
  ], {
    env: { ...process.env, DEV_NO_AUTH: "1",
      STATIC_DIR: process.env.HOME_QA_DIST || path.join(__dirname, "../dist") },
    stdio: ["ignore", "pipe", "inherit"],
  });
  const address = await Promise.race([
    once(backend.stdout, "data").then(([buf]) => Number(String(buf).trim())),
    once(backend, "exit").then(([code]) => { throw new Error(`Backend exited: ${code}`); }),
  ]);
  assert(address > 0);
  port = address;
}
async function stopBackend() {
  if (!backend || backend.exitCode !== null || backend.signalCode !== null) return;
  const exited = once(backend, "exit");
  backend.kill();
  await exited;
}
const proxy = http.createServer((req, res) => {
  const stream = req.url.startsWith("/api/stream?");
  if (stream) streamRequests++;
  if (stream && blocked) {
    failures++;
    res.writeHead(502).end("Backend unavailable");
    return;
  }
  if (expired && req.url === "/api/whoami") {
    expiredProbes++;
    res.writeHead(302, { Location: "/test-login" }).end();
    return;
  }
  const upstream = http.request({ host: "127.0.0.1", port, path: req.url, headers: req.headers }, (r) => {
    res.writeHead(r.statusCode, r.headers);
    r.on("error", () => stream ? res.end() : res.destroy());
    r.pipe(res);
  });
  upstream.on("error", () => res.headersSent ? res.destroy() : res.writeHead(502).end());
  res.on("close", () => upstream.destroy());
  req.pipe(upstream);
});

async function save(page, name, options) {
  if (shots) await page.screenshot({ path: path.join(shots, `${tag}-${name}.png`), ...options });
}

async function h1(browser, url) {
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, reducedMotion: "reduce" });
  try {
    await page.addInitScript(() => {
      window.testPageId = Math.random();
      const Native = window.EventSource;
      window.EventSource = class extends Native {
        constructor(...args) {
          super(...args);
          window.testStream = this;
        }
      };
    });
    // The weather reading exercises SSE without the load of a WebGL scene.
    await page.route("**/assets/globe.gl-*.js", (route) => route.fulfill({
      contentType: "text/javascript", body: "export default class { constructor() { throw new Error() } }",
    }));
    await page.goto(url);
    const badge = "[title='实时数据连接']";
    const temperature = "[data-card=weather] [class*='text-[58px]']";
    const live = (timeout) => until(async () => (await page.locator(badge).innerText()).includes("实时"), "SSE did not become live", timeout);
    await live();
    await page.locator(temperature).waitFor();
    await page.getByText("globe unavailable (WebGL)", { exact: false }).waitFor();
    await page.evaluate(() => Promise.race([document.fonts.ready, new Promise((resolve) => setTimeout(resolve, 1500))]).then(() => true));
    const pageId = await page.evaluate(() => window.testPageId);
    console.log("H1 initial badge", await page.locator(badge).innerText());
    blocked = true;
    const rejected = page.waitForResponse((r) => r.url().includes("/api/stream?") && r.status() === 502);
    await stopBackend();
    await rejected;
    await until(() => page.evaluate(() => window.testStream?.readyState === EventSource.CLOSED), "EventSource did not close");
    await save(page, "h1-offline");
    console.log("H1 after backend stop and HTTP 502", { failures, readyState: 2, badge: await page.locator(badge).innerText() });
    // A longer outage: retries must back off (about 1 s, 2 s, 4 s...), not hammer the proxy.
    await delay(7500);
    console.log("H1 502s during a 7.5 s outage", failures);
    assert(failures >= 2 && failures <= 4, `expected 2-4 attempts with backoff, got ${failures}`);
    await startBackend();
    const recoveredAt = Date.now();
    const atRecovery = streamRequests;
    blocked = false;
    try {
      await live(30_000);
    } catch (error) {
      console.log("H1 after recovery window", { newRequests: streamRequests - atRecovery, badge: await page.locator(badge).innerText() });
      throw error;
    }
    const recoveryMs = Date.now() - recoveredAt;
    assert.equal(await page.evaluate(() => window.testPageId), pageId, "must recover without a reload");
    await until(async () => Number(await page.locator(temperature).innerText()) > 0, "temperature missing");
    const first = await page.locator(temperature).innerText();
    await until(async () => (await page.locator(temperature).innerText()) !== first, "temperature stopped updating", 5_000);
    await save(page, "h1-recovered");
    console.log("H1 recovered", { recoveryMs, temperature: [first, await page.locator(temperature).innerText()] });

    await page.evaluate(() => sessionStorage.setItem("hl_relogin_at", String(Date.now())));
    blocked = expired = true;
    // Counted at the proxy: Chrome does not report a redirect: "manual" fetch as a page response.
    const probesBefore = expiredProbes;
    await stopBackend();
    await until(() => expiredProbes > probesBefore, "session was not checked", 15_000);
    await until(() => page.evaluate(() => window.testStream?.readyState === EventSource.CLOSED), "expired stream did not close");
    const requestsAtExpiry = streamRequests;
    await delay(3500);
    assert.equal(streamRequests, requestsAtExpiry, "expired session must stop custom reconnects");
    assert.equal(await page.evaluate(() => window.testPageId), pageId, "preserve the session reload throttle");
    console.log("H1 expired session remained offline with no retries during the reload throttle");
  } finally {
    await page.close();
    blocked = expired = false;
    if (!port || backend.signalCode) await startBackend();
  }
}

const card = (page, id) => page.locator(`[data-card=${id}]`);
const tile = (page, name) => page.locator("a.tile").filter({
  has: page.getByText(name, { exact: true }),
});

async function openHome(browser, url, mobile = false, webgl = false) {
  const page = await browser.newPage({
    viewport: mobile ? { width: 390, height: 844 } : { width: 1440, height: 900 },
    isMobile: mobile, hasTouch: mobile, reducedMotion: "reduce",
  });
  page.on("console", (message) => {
    if (message.type() === "error" && message.text().includes("render error")) console.error(message.text());
  });
  page.on("pageerror", (error) => console.error("Browser error", error.message));
  if (!webgl) await page.route("**/assets/globe.gl-*.js", (route) => route.fulfill({
    contentType: "text/javascript", body: "export default class { constructor() { throw new Error() } }",
  }));
  await page.goto(url);
  await card(page, "greet").waitFor();
  await page.locator("a.tile").first().waitFor();
  await page.evaluate(() => Promise.race([document.fonts.ready, new Promise((resolve) => setTimeout(resolve, 1500))]).then(() => true));
  return page;
}

async function m1(browser, url) {
  for (const name of ["whoami", "GitHub", "GitHub Pages"]) {
    const page = await openHome(browser, url);
    try {
      await tile(page, name).evaluate((el) => el.scrollIntoView({ block: "center" }));
      await tile(page, name).hover();
      const tooltip = page.getByRole("tooltip");
      await tooltip.waitFor();
      const { x, width } = await tooltip.boundingBox();
      const sw = await page.evaluate(() => document.documentElement.scrollWidth);
      console.log("M1", name, { left: Math.round(x), right: Math.round(x + width), sw });
      assert(x >= 0 && x + width <= 1440 && sw === 1440);
    } finally {
      await page.close();
    }
  }
}

async function m2(browser, url) {
  const page = await openHome(browser, url);
  try {
    const snapshot = require(path.join(process.env.HOME_QA_FIXTURES, "topic-appinfo.json"));
    const failures = [];
    for (const service of ["jellyfin", "immich", "paperless"]) {
      const element = card(page, `m-${service}`);
      const actual = await element.innerText();
      console.log("M2", service, actual.replace(/\s+/g, " "));
      if ((await element.getByRole("status").filter({ hasText: snapshot.apps[service].error }).count()) !== 1) failures.push(service);
    }
    assert.deepEqual(failures, []);
    for (const [event, expected] of [
      [": waiting\n\n", "loading…"],
      [`event: appinfo\ndata: {"ok":true,"apps":{}}\n\n`, "暂无数据"],
      [`event: appinfo\ndata: {"ok":true,"apps":{"jellyfin":{"metrics":[{"label":"正在播放","value":0}]}}}\n\n`,
        "0 个播放中"],
    ]) {
      await page.route("**/api/stream?*", (route) => route.fulfill({
        contentType: "text/event-stream", body: event,
      }));
      await page.evaluate(() => localStorage.clear());
      await page.reload();
      await card(page, "m-jellyfin").getByText(expected, { exact: false }).first().waitFor({ timeout: 5000 });
      await page.unroute("**/api/stream?*");
      console.log("M2 state", expected);
    }
  } finally {
    await page.close();
  }
}

async function swipe(page, x0, y0, x1, y1) {
  const cdp = await page.context().newCDPSession(page);
  const send = (type, touchPoints) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints });
  await send("touchStart", [{ x: x0, y: y0 }]);
  for (let i = 1; i <= 10; i++) {
    await send("touchMove", [{ x: x0 + (x1 - x0) * i / 10, y: y0 + (y1 - y0) * i / 10 }]);
    await delay(20);
  }
  await send("touchEnd", []);
  await delay(750);
  await cdp.detach();
}

async function m3(browser, url) {
  const page = await openHome(browser, url, true, true);
  try {
    const canvas = card(page, "globe").locator("canvas");
    await canvas.waitFor();
    const hero = page.locator(".snap-row");
    await hero.evaluate((el) => el.scrollTo({ left: el.scrollWidth, behavior: "instant" }));
    await delay(450);
    const { x, y, width, height } = await canvas.boundingBox();
    const touchAction = await canvas.evaluate((el) => getComputedStyle(el).touchAction);
    await swipe(page, x + width / 2, y + height - 40, x + width / 2, y + 30);
    const vertical = await page.evaluate(() => scrollY);
    await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
    const before = await hero.evaluate((el) => el.scrollLeft);
    await swipe(page, x + 30, y + height / 2, x + width - 30, y + height / 2);
    const after = await hero.evaluate((el) => el.scrollLeft);
    console.log("M3", { touchAction, vertical, horizontal: [before, after] });
    assert(vertical > 40 && after < before - 40);
  } finally {
    await page.close();
  }
}

async function m4(browser, url) {
  const page = await openHome(browser, url);
  try {
    const greet = await card(page, "greet").ariaSnapshot();
    const globe = await card(page, "globe").ariaSnapshot();
    console.log("M4 greet", greet);
    console.log("M4 globe", globe);
    assert.match(greet, /\d{2}:\d{2}/);
    assert.match(globe, /雷克雅未克[\s\S]{0,140}\d{2}:\d{2}/);
    assert.doesNotMatch(`${greet}\n${globe}`, /0 1 2 3 4 5 6 7 8 9/);
  } finally {
    await page.close();
  }
}

async function m5(browser, url) {
  const problems = [];
  for (const mobile of [false, true]) {
    const page = await openHome(browser, url, mobile);
    try {
      const truncated = await page.locator("a.tile").evaluateAll((tiles) => tiles.flatMap((a) => {
        const name = a.querySelector("div > span.text-blue");
        return name && (name.scrollWidth > name.clientWidth + 1 || name.scrollHeight > name.clientHeight + 1)
          ? [name.textContent] : [];
      }));
      const subtitle = tile(page, "Forgejo").getByText(/git\.dev\.example/).first();
      const clippedSubtitle = await subtitle.evaluate((el) => el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1);
      console.log("M5", mobile ? 390 : 1440, { truncated, clippedSubtitle });
      if (truncated.length || clippedSubtitle) problems.push(mobile ? 390 : 1440);
    } finally {
      await page.close();
    }
  }
  assert.deepEqual(problems, []);
}

async function layout(browser, url) {
  for (const mobile of [false, true]) {
    const page = await openHome(browser, url, mobile, true);
    try {
      await card(page, "globe").locator("canvas").waitFor();
      await delay(1500);
      const width = mobile ? 390 : 1440;
      await save(page, `home-${width}`);
      await save(page, `home-${width}-full`, { fullPage: true });
      const cards = await page.locator("[data-card], .tile, section.card:has(> .chip)").evaluateAll((elements) =>
        elements.map((el) => {
          const { x, y, width, height } = el.getBoundingClientRect();
          return [el.dataset.card || el.querySelector("span")?.textContent, ...[x, y, width, height].map(Math.round)];
        }));
      console.log("LAYOUT", width, JSON.stringify(cards));
    } finally {
      await page.close();
    }
  }
}

(async () => {
  await startBackend();
  proxy.listen(0, "127.0.0.1");
  await once(proxy, "listening");
  const browser = await chromium.launch({ channel: process.env.HOME_QA_BROWSER, args: ["--enable-unsafe-swiftshader"] });
  try {
    const url = `http://127.0.0.1:${proxy.address().port}/`;
    for (const [name, run] of Object.entries({ H1: h1, M1: m1, M2: m2, M3: m3, M4: m4, M5: m5, layout })) {
      if (!selected.has(name)) continue;
      try {
        await run(browser, url);
        console.log(`${name} PASS`);
      } catch (error) {
        console.error(`${name} FAIL`, error);
        process.exitCode = 1;
      }
    }
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
}).finally(async () => {
  proxy.closeAllConnections();
  proxy.close();
  await stopBackend();
});
